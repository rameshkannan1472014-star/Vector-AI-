#!/usr/bin/env python3
"""Run bounded, keyless structured-brain ingestion over approved stored documents.

The API itself enforces permission_status='approved'. This runner only sends the
existing collector secret through HTTPS and never prints or persists it.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = os.getenv("VECTOR_BRAIN_INGEST_URL", "").strip()
COLLECTOR_KEY = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
BATCH_SIZE = max(1, min(int(os.getenv("VECTOR_BRAIN_BATCH_SIZE", "50")), 200))
MAX_BATCHES = max(1, min(int(os.getenv("VECTOR_BRAIN_MAX_BATCHES", "100")), 500))


def post_batch(after_id: int) -> dict:
    query = urllib.parse.urlencode({"limit": BATCH_SIZE, "after_id": after_id})
    request = urllib.request.Request(
        f"{BASE_URL}?{query}",
        data=b"",
        headers={
            "X-Vector-Collector-Key": COLLECTOR_KEY,
            "Accept": "application/json",
            "User-Agent": "Vector-Brain-Ingestion-Runner/1.0",
        },
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                payload = json.loads(response.read().decode("utf-8"))
                if not isinstance(payload, dict) or payload.get("ok") is not True:
                    raise RuntimeError("Brain ingestion returned an unexpected response.")
                return payload
        except urllib.error.HTTPError as exc:
            # Authentication/configuration errors are not transient.
            if exc.code in (400, 401, 403, 404, 422):
                raise RuntimeError(f"Brain ingestion rejected the request (HTTP {exc.code}).") from exc
            if attempt == 3:
                raise
        except (TimeoutError, urllib.error.URLError, json.JSONDecodeError):
            if attempt == 3:
                raise
        delay = min(2 ** (attempt + 1), 15)
        print(f"Temporary ingestion request failure; retrying in {delay}s.")
        time.sleep(delay)


def main() -> int:
    if not BASE_URL.startswith("https://"):
        print("VECTOR_BRAIN_INGEST_URL must be an HTTPS URL.")
        return 2
    if not COLLECTOR_KEY:
        print("Missing VECTOR_COLLECTOR_KEY; refusing to run.")
        return 2

    after_id = 0
    totals = {
        "documents_scanned": 0,
        "sources_upserted": 0,
        "concepts_upserted": 0,
        "examples_upserted": 0,
        "errors_upserted": 0,
        "relationships_upserted": 0,
    }

    for batch_number in range(1, MAX_BATCHES + 1):
        result = post_batch(after_id)
        scanned = int(result.get("documents_scanned", 0))
        next_after_id = int(result.get("next_after_id", after_id))
        if scanned == 0:
            print("No more approved documents to process.")
            break
        if next_after_id <= after_id:
            raise RuntimeError("Ingestion cursor did not advance; stopping to prevent a loop.")

        for key in totals:
            totals[key] += int(result.get(key, 0))
        after_id = next_after_id
        print(
            f"Batch {batch_number}: scanned {scanned}; "
            f"concepts {result.get('concepts_upserted', 0)}; "
            f"examples {result.get('examples_upserted', 0)}; "
            f"errors {result.get('errors_upserted', 0)}."
        )
        if not result.get("has_more", False):
            break
    else:
        print(f"Safety limit reached after {MAX_BATCHES} batches; rerun to continue.")

    print("Structured brain ingestion totals:")
    print(json.dumps(totals, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
