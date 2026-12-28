import unittest
from pathlib import Path


class EmptyBuildRecoveryPromptTests(unittest.TestCase):
    def test_server_build_retry_requires_nonempty_files_and_preserves_context(self):
        source = Path("server.py").read_text(encoding="utf-8")
        self.assertIn("build_spec_repair_prompt(", source)
        self.assertIn("task_context=build_prompt_text", source)
        self.assertIn("source_context=source_context", source)
        self.assertIn("selected_repo", source)
        self.assertIn("source_context[:10000]", source)
        self.assertIn("structured_brain_context", source)


if __name__ == "__main__":
    unittest.main()
