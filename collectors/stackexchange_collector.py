#!/usr/bin/env python3
"""Collect attributed Stack Exchange Q&A for Vector's retrieval database.

This is retrieval (RAG), not model training. Only items whose API-provided
content_license is an explicitly supported CC BY-SA version are stored.
Attribution, original links, author links, and license links are retained.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any

API_ROOT = "https://api.stackexchange.com/2.3"
INGEST_URL = os.getenv(
    "VECTOR_INGEST_URL",
    "https://vector-ai-izgf.onrender.com/api/knowledge/ingest",
).strip()
COLLECTOR_KEY = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
STACKEXCHANGE_KEY = os.getenv("STACKEXCHANGE_KEY", "").strip()
SITE = os.getenv("STACKEXCHANGE_SITE", "stackoverflow").strip() or "stackoverflow"
MAX_QUESTIONS = max(1, min(int(os.getenv("STACKEXCHANGE_MAX_QUESTIONS", "20")), 50))
MAX_ANSWERS_PER_QUESTION = max(0, min(int(os.getenv("STACKEXCHANGE_MAX_ANSWERS", "3")), 5))
TAGS = os.getenv(
    "STACKEXCHANGE_TAGS",
    "python;fastapi;django;flask;reactjs;node.js;postgresql;api",
).strip()

ALLOWED_LICENSES = {
    "CC BY-SA 2.5",
    "CC BY-SA 3.0",
    "CC BY-SA 4.0",
}


class TextExtractor(HTMLParser):
    """Convert API HTML to readable text while preserving code block boundaries."""
    BLOCK_TAGS = {
        "p", "div", "br", "pre", "blockquote", "li", "ul", "ol",
        "h1", "h2", "h3", "h4", "tr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "code":
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCK_TAGS or tag == "code":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def text(self) -> str:
        value = html.unescape("".join(self.parts))
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r"\n[ \t]*\n+", "\n\n", value)
        return value.strip()


def html_to_text(value: str) -> str:
    parser = TextExtractor()
    parser.feed(value or "")
    parser.close()
    return parser.text()


def license_is_allowed(value: str) -> bool:
    return (value or "").strip() in ALLOWED_LICENSES


def request_json(endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
    query = dict(params)
    query.update({"site": SITE, "filter": "withbody"})
    if STACKEXCHANGE_KEY:
        query["key"] = STACKEXCHANGE_KEY
    url = f"{API_ROOT}/{endpoint.lstrip('/')}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Vector-Knowledge-Collector/1.0", "Accept": "application/json"},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read(5_000_001).decode("utf-8"))
            if payload.get("backoff"):
                time.sleep(min(int(payload["backoff"]), 30))
            return payload
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 502, 503) and attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("Stack Exchange request retry limit reached")


def attribution(owner: dict[str, Any] | None, source_url: str, license_name: str) -> str:
    owner = owner or {}
    author = str(owner.get("display_name") or "Unknown author")
    author_url = str(owner.get("link") or "")
    license_url = {
        "CC BY-SA 2.5": "https://creativecommons.org/licenses/by-sa/2.5/",
        "CC BY-SA 3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
        "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    }.get(license_name, "")
    return (
        f"Attribution: {author}" + (f" ({author_url})" if author_url else "") +
        f". Original source: {source_url}. License: {license_name} ({license_url})."
    )


def make_document(item: dict[str, Any], kind: str) -> dict[str, Any] | None:
    license_name = str(item.get("content_license") or "").strip()
    if not license_is_allowed(license_name):
        return None

    body = html_to_text(str(item.get("body") or ""))
    if len(body) < 40:
        return None

    question = item
    if kind == "answer":
        question_title = str(item.get("question_title") or "Stack Exchange answer")
        question_url = str(item.get("question_link") or "")
        source_url = str(item.get("link") or question_url)
        title = f"Stack Exchange answer: {question_title}"[:300]
        framework = ""
        topic = "answer"
    else:
        source_url = str(item.get("link") or "")
        title = str(item.get("title") or "Stack Exchange question")[:300]
        framework = ""
        topic = "question"

    if not source_url.startswith("https://"):
        return None

    tags = item.get("tags") or question.get("tags") or []
    question_reference = (
        f"Related question: {item.get('question_link')}\n"
        if kind == "answer" and item.get("question_link") else ""
    )
    content = (
        f"{attribution(item.get('owner'), source_url, license_name)}\n"
        f"{question_reference}\n"
        f"Question context: {question_title if kind == 'answer' else title}\n\n"
        f"{body}"
    )
    if len(content) > 24000:
        content = content[:24000]

    return {
        "source_type": "stackexchange",
        "title": title,
        "url": source_url,
        "content": content,
        "language": " / ".join(str(tag) for tag in tags[:8])[:80] or None,
        "framework": framework or None,
        "topic": topic,
        "license_name": license_name,
        "permission_status": "approved",
        "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }


def ingest(payload: dict[str, Any]) -> bool:
    request = urllib.request.Request(
        INGEST_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Vector-Collector-Key": COLLECTOR_KEY,
            "User-Agent": "Vector-Knowledge-Collector/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=40) as response:
        result = json.loads(response.read().decode("utf-8"))
    return bool(result.get("saved"))


def collect() -> tuple[int, int]:
    if not COLLECTOR_KEY:
        raise RuntimeError("Missing VECTOR_COLLECTOR_KEY.")
    if not INGEST_URL.startswith("https://"):
        raise RuntimeError("VECTOR_INGEST_URL must use HTTPS.")
    if not re.fullmatch(r"[a-z0-9.-]{2,50}", SITE):
        raise RuntimeError("Invalid STACKEXCHANGE_SITE value.")

    saved = 0
    skipped = 0
    pages = 2
    for page in range(1, pages + 1):
        response = request_json(
            "questions",
            {
                "order": "desc",
                "sort": "activity",
                "tagged": TAGS,
                "pagesize": MAX_QUESTIONS,
                "page": page,
            },
        )
        for question in response.get("items", []):
            question_doc = make_document(question, "question")
            if question_doc:
                saved += int(ingest(question_doc))
            else:
                skipped += 1

            if MAX_ANSWERS_PER_QUESTION:
                question_id = question.get("question_id")
                if question_id:
                    answers = request_json(
                        f"questions/{int(question_id)}/answers",
                        {
                            "order": "desc",
                            "sort": "votes",
                            "pagesize": MAX_ANSWERS_PER_QUESTION,
                        },
                    )
                    for answer in answers.get("items", []):
                        answer["question_title"] = question.get("title", "")
                        answer["question_link"] = question.get("link", "")
                        answer["tags"] = question.get("tags", [])
                        answer_doc = make_document(answer, "answer")
                        if answer_doc:
                            saved += int(ingest(answer_doc))
                        else:
                            skipped += 1
        if not response.get("has_more"):
            break

    return saved, skipped


def main() -> int:
    try:
        saved, skipped = collect()
        print(f"Stack Exchange collection complete: {saved} documents saved/updated; {skipped} items skipped (unsupported licence or insufficient content).")
        return 0
    except Exception as exc:
        print(f"Stack Exchange collection failed: {type(exc).__name__}: {str(exc)[:200]}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
