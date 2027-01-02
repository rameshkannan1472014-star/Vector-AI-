import unittest
import ast
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from groq_retry import ProviderRateLimitError, run_with_groq_retry


def provider_error(status=429, delay=None):
    error = RuntimeError("requests per minute")
    error.status_code = status
    error.response = SimpleNamespace(headers={"retry-after": delay} if delay else {})
    return error


class GroqRetryTests(unittest.TestCase):
    def test_honors_retry_after_then_succeeds(self):
        operation = Mock(side_effect=[provider_error(delay="6"), "result"])
        sleep = Mock()
        self.assertEqual(run_with_groq_retry(operation, sleep=sleep), "result")
        sleep.assert_called_once_with(6.0)
        self.assertEqual(operation.call_count, 2)

    def test_does_not_wait_beyond_budget(self):
        operation = Mock(side_effect=provider_error(delay="60"))
        sleep = Mock()
        with self.assertRaisesRegex(ProviderRateLimitError, "60 seconds"):
            run_with_groq_retry(operation, sleep=sleep)
        sleep.assert_not_called()
        self.assertEqual(operation.call_count, 1)

    def test_repeated_limits_stop_at_attempt_cap(self):
        operation = Mock(side_effect=provider_error())
        sleep = Mock()
        with self.assertRaises(ProviderRateLimitError):
            run_with_groq_retry(operation, sleep=sleep)
        self.assertEqual(operation.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4])

    def test_other_errors_are_not_retried(self):
        error = provider_error(status=400)
        operation = Mock(side_effect=error)
        sleep = Mock()
        with self.assertRaises(RuntimeError) as raised:
            run_with_groq_retry(operation, sleep=sleep)
        self.assertIs(raised.exception, error)
        sleep.assert_not_called()

    def test_per_file_generation_propagates_rate_limit(self):
        from agent_build import generate_build_spec_in_phases

        def generate(prompt, tokens, json_mode):
            if json_mode:
                return '{"files":[{"path":"app.js","purpose":"Implement calculator"}]}'
            raise ProviderRateLimitError("Retry after 6 seconds.")

        with self.assertRaisesRegex(ProviderRateLimitError, "6 seconds"):
            generate_build_spec_in_phases(generate, "", "Build a calculator", "owner/repo")

    def test_transport_does_not_retry_again_after_rate_limit(self):
        source = (Path(__file__).resolve().parents[1] / "server.py").read_text(encoding="utf-8")
        node = next(n for n in ast.parse(source).body
                    if isinstance(n, ast.FunctionDef) and n.name == "generate_groq_coding_response")
        namespace = {
            "os": os, "GROQ_PROMPT_CHAR_LIMIT": 4800, "GROQ_SAFE_REQUEST_TOKEN_BUDGET": 4500,
            "SYSTEM_INSTRUCTION": "", "OpenAICompatibleClient": Mock(return_value=Mock()),
            "_compact_groq_prompt": lambda prompt, **kw: prompt,
            "_groq_completion_budget": lambda prompt, requested: 1000,
            "get_groq_model_candidates": lambda: ["model"],
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), "server.py", "exec"), namespace)
        with patch.dict(os.environ, {"GROQ_API_KEY": "test"}), \
                patch("groq_retry.run_with_groq_retry", side_effect=ProviderRateLimitError("Retry after 6 seconds")) as retry:
            with self.assertRaises(ProviderRateLimitError):
                namespace["generate_groq_coding_response"]("task")
        retry.assert_called_once()


if __name__ == "__main__":
    unittest.main()
