"""Offline tests for transient HTTP retry handling in the GitHub collector."""
import unittest
import urllib.error

from collectors.github_collector import RETRYABLE_HTTP_STATUS, retry_delay


class GitHubCollectorRetryTests(unittest.TestCase):
    def test_common_transient_server_errors_are_retryable(self):
        for status in (408, 425, 429, 500, 502, 503, 504):
            self.assertIn(status, RETRYABLE_HTTP_STATUS)

    def test_retry_after_is_respected_and_bounded(self):
        error = urllib.error.HTTPError(
            "https://example.invalid", 502, "Bad Gateway",
            {"Retry-After": "7"}, None,
        )
        self.assertEqual(retry_delay(error, 0), 7)
        too_long = urllib.error.HTTPError(
            "https://example.invalid", 503, "Unavailable",
            {"Retry-After": "90"}, None,
        )
        self.assertEqual(retry_delay(too_long, 0), 30)

    def test_exponential_backoff_is_bounded(self):
        error = urllib.error.HTTPError(
            "https://example.invalid", 502, "Bad Gateway", {}, None,
        )
        self.assertEqual(retry_delay(error, 0), 2)
        self.assertEqual(retry_delay(error, 1), 4)
        self.assertLessEqual(retry_delay(error, 10), 20)


if __name__ == "__main__":
    unittest.main()
