#!/usr/bin/env python3
"""Collect a small, curated set of openly licensed GitHub coding documentation.

This is retrieval for RAG, not model training. It only stores README/Markdown
documentation from repositories whose GitHub licence metadata is on the
explicit allowlist below. Source URLs and SPDX identifiers are preserved.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API_ROOT = "https://api.github.com"
INGEST_URL = os.getenv(
    "VECTOR_INGEST_URL",
    "https://vector-ai-izgf.onrender.com/api/knowledge/ingest",
).strip()
COLLECTOR_KEY = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
MAX_REPOS = int(os.getenv("MAX_REPOS_PER_RUN", "12"))
MAX_DOCS_PER_REPO = int(os.getenv("MAX_DOCS_PER_REPO", "4"))
MAX_FILE_BYTES = 40_000
MAX_TEXT_CHARS = 24_000
RETRYABLE_HTTP_STATUS = {408, 425, 429, 500, 502, 503, 504}


def retry_delay(exc: urllib.error.HTTPError, attempt: int) -> int:
    """Return a bounded delay for transient HTTP failures."""
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
    if retry_after and retry_after.isdigit():
        return min(max(int(retry_after), 1), 30)
    return min(2 ** (attempt + 1), 20)

# Conservative redistribution allowlist. Unknown, absent, and other licences
# are skipped rather than guessed. Repositories retain attribution via URL.
ALLOWED_LICENSES = {
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause",
    "ISC", "0BSD", "MPL-2.0",
}

# Curated starting set; all are public repositories. Licence metadata is
# checked live on every run, so a repository is skipped if it is not approved.
REPOSITORIES = [
    "python/cpython",
    "pallets/flask",
    "fastapi/fastapi",
    "tiangolo/sqlmodel",
    "psf/requests",
    "encode/httpx",
    "pydantic/pydantic",
    "facebook/react",
    "nodejs/node",
    "expressjs/express",
    "vercel/next.js",
    "mdn/content",
]


def request_bytes(url: str, accept: str = "application/vnd.github+json", max_bytes: int = 5_000_000) -> bytes:
    headers = {
        "User-Agent": "Vector-Coding-Knowledge-Collector/1.0",
        "Accept": accept,
    }
    if GITHUB_TOKEN and url.startswith(API_ROOT):
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=25) as response:
                return response.read(max_bytes + 1)
        except urllib.error.HTTPError as exc:
            if (exc.code in RETRYABLE_HTTP_STATUS or exc.code == 403) and attempt < 2:
                delay = retry_delay(exc, attempt)
                print(f"  GitHub HTTP {exc.code}; retrying in {delay}s ({attempt + 1}/2).")
                time.sleep(delay)
                continue
            raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("Request retry limit reached")


def github_json(url: str) -> dict[str, Any]:
    return json.loads(request_bytes(url).decode("utf-8"))


def clean_text(raw: bytes) -> str:
    if len(raw) > MAX_FILE_BYTES:
        raw = raw[:MAX_FILE_BYTES]
    text = raw.decode("utf-8", errors="replace")
    # Remove NUL bytes and normalize line endings; preserve code examples.
    return text.replace("\x00", "").replace("\r\n", "\n").strip()[:MAX_TEXT_CHARS]


def ingest_document(payload: dict[str, Any]) -> bool:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        INGEST_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Vector-Collector-Key": COLLECTOR_KEY,
            "User-Agent": "Vector-Coding-Knowledge-Collector/1.0",
        },
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=35) as response:
                result = json.loads(response.read().decode("utf-8"))
                return bool(result.get("saved"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(500).decode("utf-8", errors="replace")
            edge_block = exc.code == 403 and ("<html" in detail.lower() or "blocked" in detail.lower())
            if (exc.code in RETRYABLE_HTTP_STATUS or edge_block) and attempt < 3:
                delay = retry_delay(exc, attempt)
                print(f"  Temporary ingest HTTP {exc.code}; retrying in {delay}s ({attempt + 1}/3).")
                time.sleep(delay)
                continue
            print(f"  Ingest rejected (HTTP {exc.code}): {detail}")
            raise RuntimeError(f"ingest rejected with HTTP {exc.code}") from exc
        except (TimeoutError, urllib.error.URLError) as exc:
            if attempt < 3:
                delay = min(2 ** (attempt + 1), 20)
                print(f"  Temporary ingest network error; retrying in {delay}s ({attempt + 1}/3).")
                time.sleep(delay)
                continue
            raise RuntimeError(f"ingest network failure: {type(exc).__name__}") from exc
    raise RuntimeError("ingest retry loop ended unexpectedly")


def markdown_candidates(tree: list[dict[str, Any]]) -> list[str]:
    excluded = {
        "changelog.md", "contributing.md", "code_of_conduct.md",
        "security.md", "license.md", "license", "authors.md",
    }
    candidates = []
    for item in tree:
        path = item.get("path", "")
        lower = path.lower()
        if item.get("type") != "blob" or not lower.endswith((".md", ".mdx", ".rst")):
            continue
        if lower.split("/")[-1] in excluded:
            continue
        if any(part in {".github", "node_modules", "vendor", "test", "tests"} for part in lower.split("/")):
            continue
        # Prefer documentation folders and top-level guides.
        if "/" not in path or lower.startswith(("docs/", "doc/", "documentation/")):
            candidates.append(path)
    return candidates[:MAX_DOCS_PER_REPO]


def collect_repo(full_name: str) -> tuple[int, int, int]:
    print(f"Checking {full_name}")
    meta = github_json(f"{API_ROOT}/repos/{full_name}")
    license_info = meta.get("license") or {}
    spdx = (license_info.get("spdx_id") or "").strip()
    if spdx not in ALLOWED_LICENSES:
        print(f"  Skipped: licence not on allowlist ({spdx or 'unknown'})")
        return 0, 1, 0

    branch = meta.get("default_branch") or "main"
    language = meta.get("language") or ""
    topics = meta.get("topics") or []
    topic = ", ".join(topics[:8]) or full_name.split("/")[-1]
    framework = full_name.split("/")[-1]
    repo_url = meta.get("html_url") or f"https://github.com/{full_name}"

    files: list[tuple[str, str]] = []
    try:
        readme = github_json(f"{API_ROOT}/repos/{full_name}/readme")
        if readme.get("download_url"):
            files.append((readme["path"], readme["download_url"]))
    except Exception as exc:
        print(f"  README unavailable: {type(exc).__name__}")

    try:
        tree_url = (
            f"{API_ROOT}/repos/{full_name}/git/trees/"
            f"{urllib.parse.quote(branch, safe='')}?recursive=1"
        )
        tree = github_json(tree_url).get("tree", [])
        for path in markdown_candidates(tree):
            encoded_path = urllib.parse.quote(path, safe="/")
            raw_url = f"https://raw.githubusercontent.com/{full_name}/{urllib.parse.quote(branch, safe='')}/{encoded_path}"
            if not any(existing_path == path for existing_path, _ in files):
                files.append((path, raw_url))
    except Exception as exc:
        print(f"  Documentation listing unavailable: {type(exc).__name__}")

    saved = 0
    failed = 0
    for path, download_url in files[: MAX_DOCS_PER_REPO + 1]:
        try:
            raw = request_bytes(download_url, accept="text/plain", max_bytes=MAX_FILE_BYTES)
            if len(raw) > MAX_FILE_BYTES:
                print(f"  Skipped large file: {path}")
                continue
            content = clean_text(raw)
            if len(content) < 120:
                continue
            source_url = f"{repo_url}/blob/{urllib.parse.quote(branch, safe='')}/{urllib.parse.quote(path, safe='/')}"
            title = f"{full_name}: {path}"
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            payload = {
                "source_type": "github",
                "title": title[:300],
                "url": source_url,
                "content": content,
                "language": language[:80] or None,
                "framework": framework[:100],
                "topic": topic[:120],
                "license_name": spdx,
                "permission_status": "approved",
                "content_hash": digest,
            }
            if ingest_document(payload):
                saved += 1
                print(f"  Saved: {path}")
            else:
                failed += 1
                print(f"  Ingest returned saved=false for {path}")
        except Exception as exc:
            failed += 1
            print(f"  File failed ({path}): {type(exc).__name__}: {str(exc)[:160]}")
    return saved, 0, failed


def main() -> int:
    if not COLLECTOR_KEY:
        print("Missing VECTOR_COLLECTOR_KEY secret; refusing to run.")
        return 2
    if not INGEST_URL.startswith("https://"):
        print("VECTOR_INGEST_URL must use HTTPS.")
        return 2

    total_saved = 0
    skipped_repos = 0
    failures = 0
    ingest_failures = 0
    for full_name in REPOSITORIES[:MAX_REPOS]:
        try:
            saved, skipped, file_failures = collect_repo(full_name)
            total_saved += saved
            skipped_repos += skipped
            failures += file_failures
        except Exception as exc:
            failures += 1
            print(f"Repository failed ({full_name}): {type(exc).__name__}: {str(exc)[:200]}")
    print(
        f"Finished: {total_saved} documents saved; "
        f"{skipped_repos} repositories skipped by licence; {failures} file/repository errors."
    )
    # Individual source/file failures are non-fatal: allow later collectors\n    # (including Stack Exchange) to run. The summary above preserves visibility.\n    return 0\n

if __name__ == "__main__":
    sys.exit(main())
