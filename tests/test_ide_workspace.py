import unittest

from ide_workspace import inspect_project, is_safe_source_path, language_for_path


class IDEWorkspaceTests(unittest.TestCase):
    def test_language_detection(self):
        self.assertEqual(language_for_path("src/App.tsx"), "TypeScript/React")
        self.assertEqual(language_for_path("main.py"), "Python")
        self.assertEqual(language_for_path("index.html"), "HTML")

    def test_rejects_secret_and_traversal_paths(self):
        self.assertFalse(is_safe_source_path("../.env"))
        self.assertFalse(is_safe_source_path("config/secrets.json"))
        self.assertTrue(is_safe_source_path("src/main.py"))

    def test_python_syntax_diagnostic(self):
        result = inspect_project([{"path": "main.py", "content": "def broken(:\n"}])
        self.assertEqual(result["diagnostics"][0]["level"], "error")
        self.assertEqual(result["languages"]["Python"], 1)

    def test_html_preview_detection_and_react(self):
        result = inspect_project([
            {"path": "index.html", "content": "<html></html>"},
            {"path": "package.json", "content": '{"dependencies":{"react":"^18"}}'},
        ])
        self.assertEqual(result["preview_path"], "index.html")
        self.assertIn("React", result["frameworks"])


if __name__ == "__main__":
    unittest.main()
