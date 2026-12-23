#!/usr/bin/env python3
"""Collect public GitHub issue/PR/discussion metadata only.

No issue bodies, comments, discussion bodies, or user-generated text are copied
into the RAG knowledge store. This separate catalogue stores titles, URLs,
labels/categories, state, timestamps and comment counts only.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
KEY = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
INGEST_URL = os.getenv(
    "VECTOR_ACTIVITY_INGEST_URL",
    "https://vector-ai-izgf.onrender.com/api/knowledge/github-activity/ingest",
).strip()
MAX_REPOS = max(1, min(int(os.getenv("MAX_ACTIVITY_REPOS", "12")), 20))
MAX_ITEMS_PER_REPO = max(1, min(int(os.getenv("MAX_ACTIVITY_ITEMS_PER_REPO", "8")), 15))
TOPICS = [
    "topic:python stars:>100", "topic:fastapi stars:>50",
    "topic:django stars:>50", "topic:flask stars:>50",
    "topic:react stars:>100", "topic:nodejs stars:>100",
    "topic:typescript stars:>100", "topic:machine-learning stars:>100",
]


def request_json(url: str, method: str = "GET", body: dict | None = None) -> dict:
    headers = {
        "User-Agent": "Vector-GitHub-Activity-Indexer/1.0",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=25) as response:
                return json.loads(response.read(4_000_000).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429) and attempt < 2:
                delay = exc.headers.get("Retry-After", "")
                time.sleep(min(int(delay), 30) if delay.isdigit() else 2 ** (attempt + 1))
                continue
            raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("GitHub API retry limit reached")


def discover_repositories() -> list[str]:
    repos: list[str] = []
    seen: set[str] = set()
    for query in TOPICS:
        url = API + "/search/repositories?" + urllib.parse.urlencode({
            "q": query, "sort": "updated", "order": "desc", "per_page": "5"
        })
        try:
            for item in request_json(url).get("items", []):
                name = item.get("full_name")
                if name and name not in seen:
                    seen.add(name)
                    repos.append(name)
        except Exception as exc:
            print(f"Repository discovery failed: {type(exc).__name__}")
    return repos[:MAX_REPOS]


def collect_repo(full_name: str) -> list[dict]:
    owner, name = full_name.split("/", 1)
    url = f"{API}/repos/{owner}/{name}/issues?" + urllib.parse.urlencode({
        "state": "all", "sort": "updated", "direction": "desc",
        "per_page": str(MAX_ITEMS_PER_REPO),
    })
    items: list[dict] = []
    for item in request_json(url):
        is_pr = "pull_request" in item
        labels = [x.get("name", "")[:80] for x in item.get("labels", []) if x.get("name")]
        items.append({
            "repository": full_name,
            "item_type": "pull_request" if is_pr else "issue",
            "title": (item.get("title") or "Untitled")[:500],
            "url": item.get("html_url", ""),
            "state": (item.get("state") or "")[:40],
            "labels": labels[:30],
            "category": None,
            "comments_count": max(0, int(item.get("comments") or 0)),
            "created_at_source": item.get("created_at"),
            "updated_at_source": item.get("updated_at"),
        })
    return items


def collect_discussions(full_name: str) -> list[dict]:
    # Best effort: GraphQL may be unavailable to a repository token. No bodies
    # are requested; only discussion metadata fields are selected.
    owner, name = full_name.split("/", 1)
    query = """
    query($owner:String!, $name:String!) {
      repository(owner:$owner, name:$name) {
        discussions(first:8, orderBy:{field:UPDATED_AT,direction:DESC}) {
          nodes { title url createdAt updatedAt comments { totalCount } category { name } }
        }
      }
    }"""
    try:
        result = request_json("https://api.github.com/graphql", "POST", {
            "query": query, "variables": {"owner": owner, "name": name}
        })
        nodes = (((result.get("data") or {}).get("repository") or {})
                 .get("discussions") or {}).get("nodes") or []
        return [{
            "repository": full_name,
            "item_type": "discussion",
            "title": (node.get("title") or "Untitled")[:500],
            "url": node.get("url", ""),
            "state": None,
            "labels": [],
            "category": ((node.get("category") or {}).get("name") or "")[:120] or None,
            "comments_count": max(0, int(((node.get("comments") or {}).get("totalCount")) or 0)),
            "created_at_source": node.get("createdAt"),
            "updated_at_source": node.get("updatedAt"),
        } for node in nodes if node.get("url", "").startswith("https://github.com/")]
    except Exception as exc:
        print(f"  Discussions unavailable for {full_name}: {type(exc).__name__}")
        return []


def main() -> int:
    if not KEY or not INGEST_URL.startswith("https://"):
        print("Missing collector key or HTTPS ingest URL; refusing to run.")
        return 2
    repos = discover_repositories()
    all_items: list[dict] = []
    errors = 0
    for repo in repos:
        try:
            entries = collect_repo(repo)
            entries.extend(collect_discussions(repo))
            all_items.extend(entries)
            print(f"Indexed metadata for {repo}: {len(entries)} items")
        except Exception as exc:
            errors += 1
            print(f"Failed {repo}: {type(exc).__name__}: {str(exc)[:120]}")
    saved = 0
    for start in range(0, len(all_items), 100):
        batch = {"items": all_items[start:start + 100]}
        req = urllib.request.Request(
            INGEST_URL, data=json.dumps(batch).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Vector-Collector-Key": KEY},
            method="POST",
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=35) as response:
                    saved += int(json.loads(response.read().decode()).get("saved", 0))
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read(300).decode("utf-8", errors="replace")
                edge_block = exc.code == 403 and ("<html" in detail.lower() or "blocked" in detail.lower())
                if edge_block and attempt < 3:
                    delay = 2 ** (attempt + 1)
                    print(f"Temporary hosting-edge 403; retrying batch in {delay}s ({attempt + 1}/3).")
                    time.sleep(delay)
                    continue
                errors += 1
                print(f"Metadata ingest failed: HTTP {exc.code}: {detail[:120]}")
                break
            except Exception as exc:
                errors += 1
                print(f"Metadata ingest failed: {type(exc).__name__}: {str(exc)[:120]}")
                break
    print(f"GitHub activity indexing finished: {saved} metadata records; {len(repos)} repositories; {errors} errors.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
