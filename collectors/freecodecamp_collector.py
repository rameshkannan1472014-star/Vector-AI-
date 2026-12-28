#!/usr/bin/env python3
"""Index freeCodeCamp's official course catalogue in Vector's knowledge store.

Important licensing boundary:
The freeCodeCamp repository README states that learning resources under
/curriculum are copyrighted by freeCodeCamp.org. This collector therefore
stores only course titles, official URLs, and short original index metadata.
It does NOT download, copy, transform, or ingest lesson/challenge text.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

README_URL = "https://raw.githubusercontent.com/freeCodeCamp/freeCodeCamp/main/README.md"
INGEST_URL = os.getenv(
    "VECTOR_INGEST_URL",
    "https://vector-ai-izgf.onrender.com/api/knowledge/ingest",
).strip()
COLLECTOR_KEY = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
MAX_COURSES = max(1, min(int(os.getenv("FREECODECAMP_MAX_COURSES", "40")), 100))
MAX_BYTES = 2_000_000
SOURCE_REPOSITORY = "https://github.com/freeCodeCamp/freeCodeCamp"
ATTRIBUTION = "freeCodeCamp.org"


def get_bytes(url: str, cap: int = MAX_BYTES) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Vector-freeCodeCamp-Knowledge-Indexer/1.0",
            "Accept": "text/plain",
        },
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read(cap + 1)
                if len(data) > cap:
                    raise ValueError("response exceeded size limit")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429) and attempt < 2:
                retry_after = exc.headers.get("Retry-After", "")
                delay = min(int(retry_after), 20) if retry_after.isdigit() else 2 ** (attempt + 1)
                time.sleep(delay)
                continue
            raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("freeCodeCamp README request retry limit reached")


def parse_courses(readme: str) -> list[dict[str, str]]:
    """Extract only course names and canonical freeCodeCamp course URLs."""
    pattern = re.compile(
        r"^\s*-\s+\[([^\]]{2,160})\]\((https://www\.freecodecamp\.org/learn/[^)\s]+)\)",
        re.IGNORECASE | re.MULTILINE,
    )
    courses: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in pattern.finditer(readme or ""):
        title = " ".join(match.group(1).split()).strip()
        url = match.group(2).rstrip(".,")
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc.lower() != "www.freecodecamp.org":
            continue
        if not parsed.path.startswith("/learn/"):
            continue
        canonical = url.split("#", 1)[0]
        if canonical in seen:
            continue
        seen.add(canonical)
        courses.append({"title": title, "url": canonical})
        if len(courses) >= MAX_COURSES:
            break
    return courses


def build_document(course: dict[str, str]) -> dict:
    title = course["title"]
    url = course["url"]
    # This is Vector-authored index metadata, not a copied freeCodeCamp lesson.
    content = (
        f"Official freeCodeCamp learning resource index entry: {title}. "
        f"Provider: {ATTRIBUTION}. "
        f"Official course page: {url}. "
        "This database record contains course catalogue metadata and a source pointer only. "
        "It does not contain freeCodeCamp lesson text, challenge instructions, or copied examples. "
        "When a coding question matches this topic, use this entry to identify the relevant "
        "official learning resource and consult the original page for its current lesson material."
    )
    return {
        "source_type": "freecodecamp",
        "title": f"freeCodeCamp course index: {title}"[:300],
        "url": url,
        "content": content,
        "language": "multiple",
        "framework": "freeCodeCamp",
        "topic": title[:120],
        "license_name": "Metadata-only index; curriculum lesson content not copied",
        "permission_status": "approved",
        "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }


def send_document(payload: dict) -> bool:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        INGEST_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Vector-Collector-Key": COLLECTOR_KEY,
            "User-Agent": "Vector-freeCodeCamp-Knowledge-Indexer/1.0",
        },
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                result = json.loads(response.read().decode("utf-8"))
                return bool(result.get("saved"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(400).decode("utf-8", errors="replace")
            edge_block = exc.code == 403 and ("<html" in detail.lower() or "blocked" in detail.lower())
            if edge_block and attempt < 3:
                time.sleep(2 ** (attempt + 1))
                continue
            raise RuntimeError(f"freeCodeCamp knowledge ingest rejected with HTTP {exc.code}") from exc
        except (TimeoutError, urllib.error.URLError, json.JSONDecodeError):
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError("freeCodeCamp ingest retry limit reached")


def main() -> int:
    if not COLLECTOR_KEY:
        print("Missing VECTOR_COLLECTOR_KEY; refusing to run.")
        return 2
    if not INGEST_URL.startswith("https://"):
        print("VECTOR_INGEST_URL must use HTTPS.")
        return 2

    try:
        readme = get_bytes(README_URL).decode("utf-8", errors="replace")
        courses = parse_courses(readme)
    except Exception as exc:
        print(f"Could not read freeCodeCamp's official course catalogue: {type(exc).__name__}: {str(exc)[:160]}")
        return 1

    if not courses:
        print("No official freeCodeCamp course links were found; nothing was ingested.")
        return 1

    saved = 0
    failed = 0
    for course in courses:
        try:
            if send_document(build_document(course)):
                saved += 1
                print(f"Indexed course metadata: {course['title']}")
            else:
                failed += 1
                print(f"Index returned saved=false: {course['title']}")
        except Exception as exc:
            failed += 1
            print(f"Course index failed ({course['title']}): {type(exc).__name__}: {str(exc)[:120]}")

    print(
        f"freeCodeCamp indexing complete: {saved} course metadata records saved/updated; "
        f"{failed} failures. Lesson/challenge content was not copied."
    )
    return 0 if saved else 1


if __name__ == "__main__":
    raise SystemExit(main())
