#!/usr/bin/env python3
"""Collect focused, openly licensed framework documentation for Vector RAG.

Uses GitHub's public API and raw files; it does not scrape rendered websites.
Only repositories with an explicit allowlisted SPDX licence are ingested.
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
MAX_DOCS_PER_FRAMEWORK = int(os.getenv("MAX_DOCS_PER_FRAMEWORK", "6"))
MAX_FILE_BYTES = 60_000
ALLOWED_LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "MPL-2.0"}

# Official project repositories. Their live GitHub licence metadata is checked
# every run; unknown or unapproved licences are skipped.
FRAMEWORKS = [
    ("fastapi/fastapi", "FastAPI", "Python", ("dependency", "dependencies", "tutorial", "security", "request", "response", "async")),
    ("django/django", "Django", "Python", ("topic", "tutorial", "models", "views", "request", "security", "database")),
    ("pallets/flask", "Flask", "Python", ("quickstart", "tutorial", "blueprint", "request", "application", "testing")),
    ("pydantic/pydantic", "Pydantic", "Python", ("models", "validation", "serialization", "fields", "types")),
    ("encode/starlette", "Starlette", "Python", ("requests", "responses", "routing", "middleware", "authentication")),
    ("facebook/react", "React", "JavaScript", ("learn", "reference", "hooks", "components", "state")),
    ("sqlalchemy/sqlalchemy", "SQLAlchemy", "Python", ("orm", "tutorial", "core", "async", "session", "engine")),
    ("pytest-dev/pytest", "pytest", "Python", ("getting-started", "how-to", "examples", "fixture", "monkeypatch")),
    ("microsoft/TypeScript", "TypeScript", "TypeScript", ("handbook", "modules", "types", "narrowing", "functions")),
    ("nodejs/node", "Node.js", "JavaScript", ("api", "modules", "http", "test", "async")),
    ("docker/docs", "Docker", "DevOps", ("get-started", "manuals", "build", "compose", "security")),
    ("kubernetes/website", "Kubernetes", "DevOps", ("concepts", "tasks", "tutorial", "security", "cluster")),
    ("OWASP/CheatSheetSeries", "OWASP Security", "Security", ("cheatsheets", "authentication", "authorization", "input_validation", "session_management")),
    # Additional official documentation repositories. Each repository's live
    # SPDX licence is checked by collect() before any content is ingested.
    ("golang/go", "Go", "Go", ("doc", "tutorial", "effective", "modules", "testing")),
    ("vuejs/docs", "Vue", "JavaScript", ("guide", "tutorial", "components", "reactivity", "typescript")),
    ("angular/angular", "Angular", "TypeScript", ("guide", "tutorial", "components", "routing", "forms")),
    ("sveltejs/svelte.dev", "Svelte", "JavaScript", ("docs", "tutorial", "state", "runes", "components")),
    ("laravel/docs", "Laravel", "PHP", ("installation", "routing", "eloquent", "validation", "authentication")),
    ("symfony/symfony-docs", "Symfony", "PHP", ("controller", "doctrine", "forms", "security", "routing")),
    ("spring-projects/spring-boot", "Spring Boot", "Java", ("documentation", "web", "data", "security", "testing")),
    ("vitejs/vite", "Vite", "JavaScript", ("guide", "features", "config", "build", "plugins")),
    ("prisma/docs", "Prisma", "TypeScript", ("orm", "schema", "client", "migrate", "postgresql")),
]

def get_bytes(url: str, accept: str = "application/vnd.github+json", cap: int = 5_000_000) -> bytes:
    headers = {"User-Agent": "Vector-Framework-Knowledge-Collector/1.0", "Accept": accept}
    if GITHUB_TOKEN and url.startswith(API):
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    request = urllib.request.Request(url, headers=headers)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read(cap + 1)
                if len(data) > cap:
                    raise ValueError("response exceeded size limit")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429) and attempt < 2:
                wait = exc.headers.get("Retry-After", "")
                time.sleep(min(int(wait), 30) if wait.isdigit() else 2 ** (attempt + 1))
                continue
            raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("GitHub request retry limit reached")

def github_json(url: str):
    return json.loads(get_bytes(url).decode("utf-8"))

def markdown_docs(tree: list[dict], keywords: tuple[str, ...]) -> list[str]:
    excluded = {"changelog.md", "contributing.md", "code_of_conduct.md", "security.md", "license.md"}
    scored = []
    for item in tree:
        path = item.get("path", "")
        low = path.lower()
        if item.get("type") != "blob" or not low.endswith((".md", ".mdx", ".rst")):
            continue
        if low.split("/")[-1] in excluded:
            continue
        parts = set(low.replace(".", "/").replace("-", " ").replace("_", " ").split("/"))
        if not any(p in {"docs", "doc", "documentation"} for p in parts):
            continue
        score = sum(4 for word in keywords if word in low)
        score += 3 if low.startswith(("docs/", "doc/")) else 1
        score += 2 if "en" in parts else 0
        scored.append((score, path))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [path for _, path in scored[:MAX_DOCS_PER_FRAMEWORK]]

def send_document(payload: dict) -> bool:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        INGEST_URL, data=body,
        headers={"Content-Type": "application/json", "X-Vector-Collector-Key": COLLECTOR_KEY,
                 "User-Agent": "Vector-Framework-Knowledge-Collector/1.0"},
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=40) as response:
                result = json.loads(response.read().decode("utf-8"))
                return bool(result.get("saved"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(400).decode("utf-8", errors="replace")
            edge_block = exc.code == 403 and ("<html" in detail.lower() or "blocked" in detail.lower())
            if edge_block and attempt < 3:
                delay = 2 ** (attempt + 1)
                print(f"  Temporary hosting-edge 403; retrying in {delay}s ({attempt + 1}/3).")
                time.sleep(delay)
                continue
            print(f"  Ingest rejected HTTP {exc.code}: {detail}")
            raise RuntimeError(f"ingest rejected with HTTP {exc.code}") from exc
    raise RuntimeError("ingest retry loop ended unexpectedly")

def collect(repo: str, framework: str, language: str, keywords: tuple[str, ...]) -> tuple[int, bool, int]:
    print(f"\n[{framework}] Checking official repository {repo}")
    meta = github_json(f"{API}/repos/{repo}")
    licence = (meta.get("license") or {}).get("spdx_id", "").strip()
    if licence not in ALLOWED_LICENSES:
        print(f"  Skipped: licence not approved ({licence or 'unknown'})")
        return 0, True, 0

    branch = meta.get("default_branch") or "main"
    tree_url = f"{API}/repos/{repo}/git/trees/{urllib.parse.quote(branch, safe='')}?recursive=1"
    tree = github_json(tree_url).get("tree", [])
    paths = markdown_docs(tree, keywords)
    if not paths:
        print("  No eligible documentation Markdown files found.")
        return 0, False, 0

    saved = 0
    failed = 0
    for path in paths:
        encoded_path = urllib.parse.quote(path, safe="/")
        raw_url = f"https://raw.githubusercontent.com/{repo}/{urllib.parse.quote(branch, safe='')}/{encoded_path}"
        try:
            raw = get_bytes(raw_url, accept="text/plain", cap=MAX_FILE_BYTES)
            text = raw.decode("utf-8", errors="replace").replace("\x00", "").replace("\r\n", "\n").strip()
            if len(text) < 120:
                continue
            page_url = f"{meta.get('html_url', 'https://github.com/' + repo)}/blob/{urllib.parse.quote(branch, safe='')}/{encoded_path}"
            payload = {
                "source_type": "github",
                "title": f"{framework} official docs: {path}"[:300],
                "url": page_url,
                "content": text[:24000],
                "language": language,
                "framework": framework,
                "topic": path[:120],
                "license_name": licence,
                "permission_status": "approved",
                "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
            if send_document(payload):
                saved += 1
                print(f"  Saved: {path}")
            else:
                failed += 1
                print(f"  Ingest returned saved=false for {path}")
        except Exception as exc:
            failed += 1
            print(f"  File failed ({path}): {type(exc).__name__}: {str(exc)[:140]}")
    return saved, False, failed

def main() -> int:
    if not COLLECTOR_KEY:
        print("Missing VECTOR_COLLECTOR_KEY; refusing to run.")
        return 2
    if not INGEST_URL.startswith("https://"):
        print("VECTOR_INGEST_URL must use HTTPS.")
        return 2
    total = 0
    skipped = 0
    errors = 0
    for repo, framework, language, keywords in FRAMEWORKS:
        try:
            count, was_skipped, file_failures = collect(repo, framework, language, keywords)
            total += count
            skipped += int(was_skipped)
            errors += file_failures
        except Exception as exc:
            errors += 1
            print(f"[{framework}] Repository error: {type(exc).__name__}: {str(exc)[:180]}")
    print(f"\nFramework collection complete: {total} documents saved/updated; {skipped} licence skips; {errors} file/repository errors.")
    if errors:
        print("WARNING: Some framework sources could not be collected this run; continuing so later knowledge collectors can run.")
    # Per-source failures are non-fatal. Missing credentials and invalid
    # configuration are checked above and remain fatal.
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
