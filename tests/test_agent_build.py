"""Offline tests for the GitHub-backed build proposal workflow."""
import json
import unittest

from agent_build import parse_build_spec


class AgentBuildSpecTests(unittest.TestCase):
    def test_parses_plain_json(self):
        result = parse_build_spec(json.dumps({
            "title": "Add calculator",
            "summary": "A small calculator",
            "files": [{"path": "src/calculator.py", "content": "def add(a, b): return a + b"}],
        }))
        self.assertEqual(result["files"][0]["path"], "src/calculator.py")
        self.assertEqual(result["title"], "Add calculator")

    def test_parses_fenced_json(self):
        raw = ' ```json\n{"files":[{"path":"main.py","content":"print(1)"}]}\n``` '
        result = parse_build_spec(raw)
        self.assertEqual(result["files"][0]["path"], "main.py")

    def test_rejects_path_traversal(self):
        with self.assertRaisesRegex(ValueError, "unsafe"):
            parse_build_spec(json.dumps({"files":[{"path":"../secret.txt","content":"x"}]}))

    def test_rejects_environment_files(self):
        with self.assertRaisesRegex(ValueError, "protected"):
            parse_build_spec(json.dumps({"files":[{"path":".env.production","content":"x"}]}))

    def test_rejects_workflow_modification(self):
        with self.assertRaisesRegex(ValueError, "protected"):
            parse_build_spec(json.dumps({"files":[{"path":".github/workflows/ci.yml","content":"x"}]}))

    def test_rejects_duplicate_paths(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            parse_build_spec(json.dumps({"files":[
                {"path":"main.py","content":"x"},
                {"path":"main.py","content":"y"},
            ]}))

    def test_rejects_empty_or_missing_files(self):
        with self.assertRaisesRegex(ValueError, "did not provide"):
            parse_build_spec('{"files":[]}')

    def test_rejects_oversized_file(self):
        with self.assertRaisesRegex(ValueError, "size limit"):
            parse_build_spec(json.dumps({"files":[{"path":"big.txt","content":"x"*100001}]}))


if __name__ == "__main__":
    unittest.main()
