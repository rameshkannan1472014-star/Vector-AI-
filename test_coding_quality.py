import unittest

from coding_quality import (
    completion_budget, compose_prompt, prompt_capacity, rank_references,
    repair_prompt, syntax_errors,
)


class CodingQualityTests(unittest.TestCase):
    def test_required_content_is_preserved(self):
        result = compose_prompt("task and source", [("reference", "x" * 500)], 180)
        self.assertTrue(result.startswith("task and source"))
        self.assertLessEqual(len(result), 180)
        self.assertIn("shortened", result)

    def test_oversized_required_is_rejected(self):
        with self.assertRaises(ValueError):
            compose_prompt("x" * 101, [], 100)

    def test_output_budget_accounts_for_input(self):
        capacity = prompt_capacity(7600, 2048)
        self.assertGreaterEqual(completion_budget("x" * capacity, 7600, 2048), 2048)
        with self.assertRaises(ValueError):
            completion_budget("x" * 20000, 7600, 2048)

    def test_syntax_checks_do_not_execute_code(self):
        errors = syntax_errors([
            {"path": "good.py", "content": "raise RuntimeError('never execute')"},
            {"path": "bad.py", "content": "def broken(:"},
            {"path": "bad.json", "content": "{invalid}"},
        ])
        self.assertEqual(len(errors), 2)

    def test_duplicate_and_empty_files(self):
        self.assertEqual(len(syntax_errors([
            {"path": "a.py", "content": "x = 1"},
            {"path": "a.py", "content": "x = 2"},
            {"path": "b.py", "content": ""},
        ])), 2)

    def test_rank_filters_failed_and_prefers_relevant_verified(self):
        records = [
            {"title": "React", "content": "hooks", "status": "failed"},
            {"title": "General", "content": "React", "status": "unverified"},
            {"title": "React hooks", "content": "useState", "status": "passed"},
        ]
        self.assertEqual(rank_references(records, ["react", "hooks"], 1)[0]["title"], "React hooks")

    def test_repair_includes_full_spec(self):
        prompt = repair_prompt("task", {"files": [{"path": "a.py", "content": "x = ("}]}, ["syntax"])
        self.assertIn("x = (", prompt)
        self.assertIn("syntax", prompt)


if __name__ == "__main__":
    unittest.main()
