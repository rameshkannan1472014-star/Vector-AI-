import json
import unittest
from unittest.mock import patch

import agent_build


class PlannerRecoveryTests(unittest.TestCase):
    def test_missing_purpose_retries_with_task_and_schema(self):
        responses = iter([
            json.dumps({"files": [{"path": "app.js"}]}),
            json.dumps({"files": [{"path": "app.js", "purpose": "Calculator operations"}]}),
        ])
        calls = []

        def generate(prompt, tokens, json_mode):
            calls.append((prompt, json_mode))
            return next(responses)

        result = agent_build.generate_validated_build_plan(generate, "plan", "Build a calculator")
        self.assertEqual(result["files"][0]["purpose"], "Calculator operations")
        self.assertEqual(len(calls), 2)
        self.assertIn("Build a calculator", calls[1][0])
        self.assertIn('"purpose"', calls[1][0])
        self.assertTrue(all(mode for _, mode in calls))

    def test_invalid_plans_still_fail_after_bounded_retries(self):
        calls = []

        def generate(prompt, tokens, json_mode):
            calls.append(prompt)
            return '{"files":[{"path":"app.js"}]}'

        with self.assertRaises(ValueError):
            agent_build.generate_validated_build_plan(generate, "plan", "Build a calculator")
        self.assertEqual(len(calls), 3)

    def test_file_generation_requests_plain_text(self):
        modes = []

        def generate(prompt, tokens, json_mode):
            modes.append(json_mode)
            if json_mode:
                return '{"files":[{"path":"app.js","purpose":"Implement calculator"}]}'
            return "const answer = 42;\n<<<VECTOR_FILE_COMPLETE>>>"

        with patch.object(agent_build, "parse_build_spec", side_effect=lambda raw, **kw: json.loads(raw)):
            result = agent_build.generate_build_spec_in_phases(generate, "", "Build a calculator", "owner/repo")
        self.assertEqual(modes, [True, False])
        self.assertEqual(result["files"][0]["content"], "const answer = 42;")


if __name__ == "__main__":
    unittest.main()
