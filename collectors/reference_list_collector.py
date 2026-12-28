#!/usr/bin/env python3
"""Ingest the explicitly curated references.txt list into Vector's knowledge store.

Only two source families are accepted:
- Stack Overflow questions: content is ingested only when the API reports a
  supported CC BY-SA licence, with author/source/licence attribution.
- Official Flask docs file: fetched only from pallets/flask after checking
  the repository's live SPDX licence against the collector allowlist.

This is retrieval ingestion, not model training. No page content is executed.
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

REFERENCES_URL = os.getenv(
    "VECTOR_REFERENCE_LIST_URL",
    "https://raw.githubusercontent.com/rameshkannan1472014-star/short/main/references.txt",
).strip()
INGEST_URL = os.getenv(
    "VECTOR_INGEST_URL",
    "https://vector-ai-izgf.onrender.com/api/knowledge/ingest",
).strip()
COLLECTOR_KEY = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
STACK_API = "https://api.stackexchange.com/2.3"
GITHUB_API = "https://api.github.com"
STACK_LICENSES = {
    "CC BY-SA 2.5": "https://creativecommons.org/licenses/by-sa/2.5/",
    "CC BY-SA 3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
    "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
}
GITHUB_LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "MPL-2.0"}
MAX_REFERENCE_BYTES = 100_000
MAX_DOCUMENT_CHARS = 24_000


class PlainText(HTMLParser):
    BLOCKS = {"p", "div", "br", "pre", "blockquote", "li", "ul", "ol", "h1", "h2", "h3", "h4"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS or tag == "code":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCKS or tag == "code":
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)

    def get_text(self):
        value = html.unescape("".join(self.parts))
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r"\n[ \t]*\n+", "\n\n", value)
        return value.strip()


def request_bytes(url: str, accept: str = "*/*", cap: int = 5_000_000) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("Only HTTPS source URLs are allowed.")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Vector-Reference-List-Collector/1.0", "Accept": accept},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                data = response.read(cap + 1)
            if len(data) > cap:
                raise ValueError("Source response exceeded the configured size limit.")
            return data
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 502, 503) and attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("Source request retry limit reached.")


def request_json(url: str) -> dict:
    payload = json.loads(request_bytes(url, "application/json").decode("utf-8"))
    if payload.get("error_id"):
        raise RuntimeError("Stack Exchange API error: " + str(payload.get("error_message", "unknown")))
    return payload


def extract_references(text: str) -> list[str]:
    """Accept only exact Stack Overflow question URLs and the official Flask API doc."""
    found = []
    for raw in re.findall(r"https://[^\s<>\"']+", text or ""):
        url = raw.rstrip(".,);]")
        stack = re.fullmatch(
            r"https://stackoverflow\.com/questions/([0-9]+)/[A-Za-z0-9-]+/?",
            url,
        )
        flask = url == "https://github.com/pallets/flask/blob/main/docs/api.rst"
        if (stack or flask) and url not in found:
            found.append(url)
    return found


def attribution(owner: dict, source_url: str, license_name: str) -> str:
    owner = owner or {}
    name = str(owner.get("display_name") or "Unknown author")
    author_url = str(owner.get("link") or "")
    license_url = STACK_LICENSES[license_name]
    return (
        f"Attribution: {name}" + (f" ({author_url})" if author_url else "") +
        f". Original source: {source_url}. License: {license_name} ({license_url})."
    )


def make_payload(source_type: str, title: str, url: str, content: str,
                 language: str | None, framework: str | None, topic: str,
                 license_name: str) -> dict:
    content = content.strip()[:MAX_DOCUMENT_CHARS]
    if len(content) < 40:
        raise ValueError("Fetched source content is too short to ingest.")
    return {
        "source_type": source_type,
        "title": title[:300],
        "url": url,
        "content": content,
        "language": language,
        "framework": framework,
        "topic": topic[:120],
        "license_name": license_name,
        "permission_status": "approved",
        "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }


def ingest(payload: dict) -> bool:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        INGEST_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Vector-Collector-Key": COLLECTOR_KEY,
            "User-Agent": "Vector-Reference-List-Collector/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("saved"):
        raise RuntimeError("Vector ingestion endpoint did not confirm the save.")
    return True


def collect_stackoverflow(question_id: str) -> tuple[int, int]:
    params = urllib.parse.urlencode({"site": "stackoverflow", "filter": "withbody"})
    question_data = request_json(f"{STACK_API}/questions/{question_id}?{params}")
    questions = question_data.get("items", [])
    if len(questions) != 1:
        raise RuntimeError(f"Question {question_id} was not returned by the Stack Exchange API.")
    question = questions[0]
    saved = skipped = 0
    question_license = str(question.get("content_license") or "").strip()
    if question_license in STACK_LICENSES:
        body = PlainText()
        body.feed(str(question.get("body") or ""))
        content = (
            attribution(question.get("owner"), str(question.get("link") or ""), question_license) +
            "\n\nQuestion context:\n" + str(question.get("title") or "") +
            "\n\n" + body.get_text()
        )
        payload = make_payload(
            "stackexchange", str(question.get("title") or "Stack Overflow question"),
            str(question.get("link") or ""), content,
            " / ".join(question.get("tags") or [])[:80] or None,
            None, "question", question_license,
        )
        ingest(payload)
        saved += 1
    else:
        skipped += 1
        print(f"  Skipped question {question_id}: unsupported/unknown licence {question_license!r}.")

    answer_url = f"{STACK_API}/questions/{question_id}/answers?" + urllib.parse.urlencode({
        "site": "stackoverflow", "filter": "withbody", "order": "desc",
        "sort": "votes", "pagesize": 3,
    })
    answers = request_json(answer_url).get("items", [])
    for answer in answers:
        license_name = str(answer.get("content_license") or "").strip()
        if license_name not in STACK_LICENSES:
            skipped += 1
            continue
        answer_body = PlainText()
        answer_body.feed(str(answer.get("body") or ""))
        source_url = str(answer.get("link") or question.get("link") or "")
        content = (
            attribution(answer.get("owner"), source_url, license_name) +
            "\n\nRelated question: " + str(question.get("title") or "") +
            "\nQuestion URL: " + str(question.get("link") or "") +
            "\n\nAnswer:\n" + answer_body.get_text()
        )
        payload = make_payload(
            "stackexchange", "Stack Overflow answer: " + str(question.get("title") or ""),
            source_url, content,
            " / ".join(question.get("tags") or [])[:80] or None,
            None, "answer", license_name,
        )
        ingest(payload)
        saved += 1
    return saved, skipped


def collect_flask_doc(url: str) -> tuple[int, int]:
    metadata = request_json(f"{GITHUB_API}/repos/pallets/flask")
    license_name = str((metadata.get("license") or {}).get("spdx_id") or "").strip()
    if license_name not in GITHUB_LICENSES:
        raise RuntimeError(f"Flask repository licence is not allowlisted: {license_name or 'unknown'}.")
    raw_url = "https://raw.githubusercontent.com/pallets/flask/main/docs/api.rst"
    content = request_bytes(raw_url, "text/plain", cap=MAX_DOCUMENT_CHARS * 2).decode("utf-8", errors="replace")
    payload = make_payload(
        "github", "Flask official API documentation (docs/api.rst)",
        url, content, "Python", "Flask", "API reference", license_name,
    )
    ingest(payload)
    return 1, 0


def main() -> int:
    if not COLLECTOR_KEY:
        print("Missing VECTOR_COLLECTOR_KEY; refusing to run.")
        return 2
    if not INGEST_URL.startswith("https://") or not REFERENCES_URL.startswith("https://"):
        print("Reference and ingestion URLs must use HTTPS.")
        return 2
    try:
        raw = request_bytes(REFERENCES_URL, "text/plain", MAX_REFERENCE_BYTES)
        references = extract_references(raw.decode("utf-8", errors="replace"))
        if not references:
            raise RuntimeError("No supported references found in references.txt.")
        print(f"Found {len(references)} supported references in the curated list.")
        total_saved = total_skipped = failures = 0
        for url in references:
            try:
                print(f"Processing: {url}")
                match = re.fullmatch(
                    r"https://stackoverflow\.com/questions/([0-9]+)/[A-Za-z0-9-]+/?", url
                )
                saved, skipped = (
                    collect_stackoverflow(match.group(1)) if match
                    else collect_flask_doc(url)
                )
                total_saved += saved
                total_skipped += skipped
                print(f"  Saved/updated {saved}; skipped {skipped}.")
            except Exception as exc:
                failures += 1
                print(f"  Reference failed: {type(exc).__name__}: {str(exc)[:220]}")
        print(
            f"Reference-list ingestion finished: {total_saved} saved/updated; "
            f"{total_skipped} licence skips; {failures} source failures."
        )
        return 1 if failures else 0
    except Exception as exc:
        print(f"Reference-list collector failed: {type(exc).__name__}: {str(exc)[:300]}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
