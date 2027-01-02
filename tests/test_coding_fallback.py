import io
import json
import os
import unittest
from unittest.mock import Mock, patch

from coding_fallback import local_coding_response


class LocalFallbackTests(unittest.TestCase):
    def test_sends_task_without_an_api_key(self):
        response = io.BytesIO(json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"content": "result"}}]
        }).encode())
        opener = Mock(return_value=response)
        with patch.dict(os.environ, {
            "LOCAL_CODING_MODEL_URL": "http://localhost:11434/v1",
            "LOCAL_CODING_MODEL": "local-model",
        }, clear=True):
            self.assertEqual(local_coding_response("task", 1000, True, opener=opener), "result")
        payload = json.loads(opener.call_args.args[0].data)
        self.assertEqual(payload["model"], "local-model")
        self.assertEqual(payload["messages"][1]["content"], "task")
        self.assertEqual(payload["response_format"]["type"], "json_object")

    def test_missing_configuration_is_explicit(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "not configured"):
                local_coding_response("task", 1000, False)

    def test_truncated_output_is_rejected(self):
        response = io.BytesIO(b'{"choices":[{"finish_reason":"length","message":{"content":"partial"}}]}')
        with patch.dict(os.environ, {
            "LOCAL_CODING_MODEL_URL": "http://localhost:11434/v1",
            "LOCAL_CODING_MODEL": "local-model",
        }, clear=True):
            with self.assertRaisesRegex(RuntimeError, "truncated"):
                local_coding_response("task", 1000, False, opener=Mock(return_value=response))
