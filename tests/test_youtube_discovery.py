"""Offline tests for transient YouTube video discovery."""
import json
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
import youtube_discovery


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit=-1):
        return self.payload[:limit]


class YouTubeDiscoveryTests(unittest.TestCase):
    def test_maps_results_to_individually_attributed_links_without_storage(self):
        payload = {
            "items": [{
                "id": {"videoId": "abc123"},
                "snippet": {
                    "title": "General science",
                    "description": "An introduction",
                    "channelTitle": "Example Channel",
                    "channelId": "UC123",
                    "publishedAt": "2026-12-01T00:00:00Z",
                    "thumbnails": {"medium": {"url": "https://i.ytimg.com/example.jpg"}},
                },
            }]
        }
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"}), patch.object(
            youtube_discovery.urllib.request, "urlopen", return_value=FakeResponse(payload)
        ):
            result = youtube_discovery.search_videos("science", 5, "IN")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["channel_title"], "Example Channel")
        self.assertEqual(result["results"][0]["url"], "https://www.youtube.com/watch?v=abc123")
        self.assertEqual(result["storage"], "transient_only")
        self.assertIn("not copied", result["notice"])

    def test_missing_key_returns_configuration_error(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as raised:
                youtube_discovery.search_videos("science")
        self.assertEqual(raised.exception.status_code, 503)

    def test_caps_result_count_at_ten(self):
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"}), patch.object(
            youtube_discovery.urllib.request, "urlopen", return_value=FakeResponse({"items": []})
        ) as mocked:
            youtube_discovery.search_videos("science", 99, "IN")
        request_url = mocked.call_args.args[0].full_url
        self.assertIn("maxResults=10", request_url)
        self.assertNotIn("test-key", request_url.split("?", 1)[0])


if __name__ == "__main__":
    unittest.main()
