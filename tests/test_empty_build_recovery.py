import unittest
from pathlib import Path


class EmptyBuildRecoveryPromptTests(unittest.TestCase):
    def test_server_build_retry_requires_nonempty_files_and_preserves_context(self):
        source = Path("server.py").read_text(encoding="utf-8")
        self.assertIn("must contain at least one real file", source)
        self.assertIn("files array MUST contain 1 to 12 actual files", source)
        self.assertIn("build_prompt_text[:10000]", source)
        self.assertIn("selected_repo", source)
        self.assertIn("source_context[:10000]", source)
        self.assertIn("structured_brain_context", source)


if __name__ == "__main__":
    unittest.main()
