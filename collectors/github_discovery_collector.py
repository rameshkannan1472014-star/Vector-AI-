#!/usr/bin/env python3
"""Discover useful public GitHub coding repositories and ingest licensed READMEs.

This is a daily RAG retrieval collector, not model training. Repository licence
metadata is checked live and only an explicit SPDX allowlist is accepted.
Issues, discussions, comments, and arbitrary source files are intentionally not
ingested by this collector.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
INGEST_URL = os.getenv("VECTOR_INGEST_URL", "https://vector-ai-izgf.onrender.com/api/knowledge/ingest").strip()
COLLECTOR_KEY = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
MAX_PER_TOPIC = max(1, min(int(os.getenv("MAX_DISCOVERED_PER_TOPIC", "3")), 5))
MAX_FILE_BYTES = 60_000
MAX_TEXT_CHARS = 24_000
ALLOWED_LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "MPL-2.0"}

# Search GitHub for recently updated, useful projects. Results are checked
# against live repository licence metadata before any content is ingested.
TOPICS = [
    ("topic:python stars:>100", "Python"),
    ("topic:fastapi stars:>50", "FastAPI"),
    ("topic:django stars:>50", "Django"),
    ("topic:flask stars:>50", "Flask"),
    ("topic:react stars:>100", "React"),
    ("topic:nodejs stars:>100", "Node.js"),
    ("topic:typescript stars:>100", "TypeScript"),
    ("topic:machine-learning stars:>100", "Machine Learning"),
]

def request_bytes(url: str, accept: str = "application/vnd.github+json", cap: int = 5_000_000) -> bytes:
    headers = {"User-Agent": "Vector-GitHub-Discovery-Collector/1.0", "Accept": accept}
    if GITHUB_TOKEN and url.startswith(API):
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=25) as response:
                data = response.read(cap + 1)
                if len(data) > cap:
                    raise ValueError("GitHub response exceeded size limit")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429) and attempt < 2:
                retry = exc.headers.get("Retry-After", "")
                time.sleep(min(int(retry), 30) if retry.isdigit() else 2 ** (attempt + 1))
                continue
            raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("GitHub request retry limit reached")

def github_json(url: str) -> dict:
    return json.loads(request_bytes(url).decode("utf-8"))

def discover_repositories() -> list[tuple[str, str]]:
    found: dict[str, str] = {}
    for query, category in TOPICS:
        url = API + "/search/repositories?" + urllib.parse.urlencode({
            "q": query, "sort": "updated", "order": "desc", "per_page": str(MAX_PER_TOPIC)
        })
        try:
            result = github_json(url)
            for item in result.get("items", []):
                name = item.get("full_name")
                if name and name not in found:
                    found[name] = category
            print(f"Discovery {category}: {len(result.get('items', []))} results")
        except Exception as exc:
            print(f"Discovery failed for {category}: {type(exc).__name__}: {str(exc)[:120]}")
    return list(found.items())

INGEST_FAILURES = 0


def ingest(payload: dict) -> bool:
    req = urllib.request.Request(
        INGEST_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Vector-Collector-Key": COLLECTOR_KEY,
                 "User-Agent": "Vector-GitHub-Discovery-Collector/1.0"},
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=35) as response:
                return bool(json.loads(response.read().decode("utf-8")).get("saved"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(300).decode("utf-8", errors="replace")
            edge_block = exc.code == 403 and ("<html" in detail.lower() or "blocked" in detail.lower())
            if edge_block and attempt < 3:
                delay = 2 ** (attempt + 1)
                print(f"  Temporary hosting-edge 403; retrying in {delay}s ({attempt + 1}/3).")
                time.sleep(delay)
                continue
            print(f"  Ingest HTTP {exc.code}: {detail}")
            return False
    return False

def collect_repository(full_name: str, category: str) -> int:
    meta = github_json(f"{API}/repos/{full_name}")
    licence = (meta.get("license") or {}).get("spdx_id", "").strip()
    if licence not in ALLOWED_LICENSES:
        print(f"  Skipped {full_name}: unapproved/unknown licence ({licence or 'unknown'})")
        return 0

    readme = github_json(f"{API}/repos/{full_name}/readme")
    download_url = readme.get("download_url")
    if not download_url:
        print(f"  No downloadable README: {full_name}")
        return 0
    raw = request_bytes(download_url, accept="text/plain", cap=MAX_FILE_BYTES)
    content = raw.decode("utf-8", errors="replace").replace("\x00", "").replace("\r\n", "\n").strip()
    if len(content) < 120:
        return 0

    branch = meta.get("default_branch") or "main"
    path = readme.get("path") or "README.md"
    source_url = f"{meta.get('html_url', 'https://github.com/' + full_name)}/blob/{urllib.parse.quote(branch, safe='')}/{urllib.parse.quote(path, safe='/')}"
    description = (meta.get("description") or "").strip()
    if description:
        content = f"Repository description: {description}\n\n{content}"
    payload = {
        "source_type": "github",
        "title": f"{full_name}: README ({category})"[:300],
        "url": source_url,
        "content": content[:MAX_TEXT_CHARS],
        "language": (meta.get("language") or category)[:80],
        "framework": full_name.split("/")[-1][:100],
        "topic": ", ".join((meta.get("topics") or [])[:8])[:120] or category,
        "license_name": licence,
        "permission_status": "approved",
        "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }
    global INGEST_FAILURES
    saved = ingest(payload)
    if saved:
        print(f"  Saved {full_name} ({licence})")
    else:
        INGEST_FAILURES += 1
        print(f"  Ingest failed for {full_name}")
    return int(saved)

def main() -> int:
    if not COLLECTOR_KEY:
        print("Missing VECTOR_COLLECTOR_KEY; refusing to run.")
        return 2
    if not INGEST_URL.startswith("https://"):
        print("VECTOR_INGEST_URL must use HTTPS.")
        return 2
    repos = discover_repositories()
    total = 0
    errors = 0
    for full_name, category in repos:
        try:
            total += collect_repository(full_name, category)
        except ValueError as exc:
            if "exceeded size limit" in str(exc).lower():
                print(f"  Skipped {full_name}: GitHub metadata response exceeds the collector size limit.")
                continue
            errors += 1
            print(f"Repository failed {full_name}: {type(exc).__name__}: {str(exc)[:160]}")
        except Exception as exc:
            errors += 1
            print(f"Repository failed {full_name}: {type(exc).__name__}: {str(exc)[:160]}")
    print(f"GitHub discovery complete: {total} documents saved/updated; {errors} repository errors; {INGEST_FAILURES} ingest failures; {len(repos)} repositories discovered.")
    if INGEST_FAILURES:
        print("WARNING: Some README uploads were rejected by the ingest service; continuing to later collectors.")
    # A transient ingest rejection must not prevent Stack Exchange and activity
    # indexing from running. Configuration errors remain fatal above; repository
    # discovery/read errors still fail this collector for visibility.
    return 1 if errors else 0

if __name__ == "__main__":
    raise SystemExit(main())
