"""On-demand YouTube video discovery for Vector.

This endpoint returns individual, attributed search results to the requesting user.
It deliberately does not ingest, cache, or aggregate YouTube API data in the
shared knowledge database. Search results are transient and include official
YouTube links. No video/audio/caption content is downloaded.
"""
from __future__ import annotations

import os
import urllib.error
import urllib.parse
import urllib.request
import json
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api/youtube", tags=["youtube-discovery"])
API_URL = "https://www.googleapis.com/youtube/v3/search"


def search_videos(query: str, max_results: int = 8, region_code: str = "IN") -> dict:
    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="YouTube discovery is not configured. Add YOUTUBE_API_KEY to the server environment.",
        )
    params = {
        "part": "snippet",
        "type": "video",
        "q": query,
        "maxResults": max(1, min(int(max_results), 10)),
        "regionCode": region_code,
        "key": api_key,
    }
    request = urllib.request.Request(
        API_URL + "?" + urllib.parse.urlencode(params),
        headers={"Accept": "application/json", "User-Agent": "Vector-YouTube-Discovery/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read(1_000_001).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Do not expose the request URL because it contains the API key.
        if exc.code in (400, 403):
            raise HTTPException(
                status_code=502,
                detail="YouTube rejected the request. Check that YouTube Data API v3 is enabled and the API key is valid, unrestricted for this server, and within quota.",
            ) from exc
        if exc.code == 429:
            raise HTTPException(status_code=429, detail="YouTube API quota or rate limit reached. Try again later.") from exc
        raise HTTPException(status_code=502, detail=f"YouTube API request failed (HTTP {exc.code}).") from exc
    except (TimeoutError, urllib.error.URLError, json.JSONDecodeError):
        raise HTTPException(status_code=502, detail="YouTube discovery is temporarily unavailable.")

    if payload.get("error"):
        raise HTTPException(status_code=502, detail="YouTube returned an API error.")
    results = []
    for item in payload.get("items", []):
        snippet = item.get("snippet") or {}
        video_id = (item.get("id") or {}).get("videoId")
        if not video_id:
            continue
        results.append({
            "video_id": video_id,
            "title": snippet.get("title", ""),
            "description": snippet.get("description", ""),
            "channel_title": snippet.get("channelTitle", ""),
            "channel_id": snippet.get("channelId", ""),
            "published_at": snippet.get("publishedAt"),
            "thumbnail_url": ((snippet.get("thumbnails") or {}).get("medium") or {}).get("url"),
            "url": f"https://www.youtube.com/watch?v={video_id}",
        })
    return {
        "query": query,
        "region": region_code,
        "count": len(results),
        "results": results,
        "source": "YouTube Data API v3",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "storage": "transient_only",
        "notice": "YouTube results are displayed as individual attributed records. They are not copied into Vector's shared knowledge database.",
    }


@router.get("/discover")
def discover_youtube_videos(
    q: str = Query(min_length=2, max_length=200),
    max_results: int = Query(default=8, ge=1, le=10),
    region: str = Query(default="IN", min_length=2, max_length=2),
):
    clean_query = q.strip()
    if len(clean_query) < 2:
        raise HTTPException(status_code=422, detail="Enter a topic with at least two characters.")
    clean_region = region.upper()
    if not clean_region.isalpha():
        raise HTTPException(status_code=422, detail="Region must be a two-letter country code.")
    return search_videos(clean_query, max_results, clean_region)
