import unittest
from unittest.mock import patch


class EmptyBuildRecoveryPromptTests(unittest.TestCase):
    def test_server_build_retry_requires_nonempty_files_and_preserves_task(self):
        from pathlib import Path
        source = Path("server.py").read_text(encoding="utf-8")
        self.assertIn("must contain at least one real file", source)
        self.assertIn("TASK: " + " + build_prompt_text[:10000]", source)
        self.assertIn("REPOSITORY: " + " + selected_repo", source)
        self.assertIn("files array MUST contain 1 to 12 actual files", source)


if __name__ == "__main__":
    unittest.main()
