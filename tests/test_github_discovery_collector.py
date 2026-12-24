import importlib.util
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("VECTOR_COLLECTOR_KEY", "test-key")
os.environ.setdefault("VECTOR_INGEST_URL", "https://example.invalid/ingest")

MODULE_PATH = Path(__file__).parents[1] / "collectors" / "github_discovery_collector.py"
SPEC = importlib.util.spec_from_file_location("github_discovery_collector", MODULE_PATH)
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)


class GitHubDiscoveryFailurePolicyTests(TestCase):
    @patch.object(collector, "discover_repositories", return_value=[])
    def test_ingest_failures_do_not_block_later_collectors(self, _discover):
        collector.INGEST_FAILURES = 2
        try:
            self.assertEqual(collector.main(), 0)
        finally:
            collector.INGEST_FAILURES = 0

    @patch.object(collector, "discover_repositories", return_value=[("example/repo", "Python")])
    @patch.object(collector, "collect_repository", side_effect=RuntimeError("GitHub API unavailable"))
    def test_repository_read_errors_remain_visible_as_failure(self, _collect, _discover):
        self.assertEqual(collector.main(), 1)
