import unittest
from unittest.mock import patch

from collectors import framework_docs_collector as collector


class FrameworkCollectorResilienceTests(unittest.TestCase):
    def test_repository_failure_does_not_stop_later_collectors(self):
        frameworks = [
            ("django/django", "Django", "Python", ("models",)),
            ("pallets/flask", "Flask", "Python", ("quickstart",)),
        ]
        outcomes = [
            OSError("temporary hosting-edge 403"),
            (2, False, 0),
        ]

        with (
            patch.object(collector, "COLLECTOR_KEY", "test-key"),
            patch.object(collector, "INGEST_URL", "https://example.test/ingest"),
            patch.object(collector, "FRAMEWORKS", frameworks),
            patch.object(collector, "collect", side_effect=outcomes) as collect,
        ):
            self.assertEqual(collector.main(), 0)

        self.assertEqual(collect.call_count, 2)

    def test_missing_collector_key_remains_fatal(self):
        with patch.object(collector, "COLLECTOR_KEY", ""):
            self.assertEqual(collector.main(), 2)

    def test_non_https_ingest_url_remains_fatal(self):
        with (
            patch.object(collector, "COLLECTOR_KEY", "test-key"),
            patch.object(collector, "INGEST_URL", "http://example.test/ingest"),
        ):
            self.assertEqual(collector.main(), 2)


if __name__ == "__main__":
    unittest.main()
