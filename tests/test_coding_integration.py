"""Exercise coding paths without starting the app or calling external services."""
import __future__
import ast
import asyncio
import json
import logging
import os
import re
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


def coding_functions():
    source = (Path(__file__).resolve().parents[1] / "server.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {"generate_quality_coding_response", "ask_ai", "ide_generate_code"}
    nodes = [node for node in tree.body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name in names]
    if len(nodes) != len(names):
        raise AssertionError("Missing coding functions")
    for node in nodes:
        node.decorator_list = []
    namespace = {
        "asyncio": asyncio, "os": os, "re": re, "logger": logging.getLogger(__name__),
        "PRIMARY_CHAT_PROVIDER": "groq", "normalize_provider": lambda p: p,
        "is_coding_request": lambda p: True, "_gh_edit_token": lambda r: "test",
    }
    code = compile(ast.Module(body=nodes, type_ignores=[]), str(Path("server.py")),
                   "exec", flags=__future__.annotations.compiler_flag)
    exec(code, namespace)
    return namespace


class CodingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.ns = coding_functions()

    def test_chat_keeps_task_and_uses_coding_transport(self):
        generate = Mock(return_value="complete answer")
        self.ns["generate_quality_coding_response"] = generate
        prompt = "User message:\n\nwrite a Python function\n\nAnswer as Engineer AI.\n\nContext"
        result = asyncio.run(self.ns["ask_ai"](prompt))
        self.assertEqual(result, "complete answer")
        self.assertIn("write a Python function", generate.call_args.args[0])
        self.assertFalse(generate.call_args.args[2])

    def test_transport_rejects_truncated_response(self):
        client = Mock()
        client.chat.completions.create.return_value = types.SimpleNamespace(
            choices=[types.SimpleNamespace(finish_reason="length")])
        self.ns.update({
            "OpenAICompatibleClient": Mock(return_value=client),
            "get_groq_model_candidates": lambda: ["openai/gpt-oss-120b"],
            "_GROQ_MODEL_GONE_MARKERS": (), "LAST_GROQ_MODEL": {},
        })
        with patch.dict(os.environ, {"GROQ_API_KEY": "test", "GROQ_CODING_REQUEST_TOKEN_BUDGET": "7600"}):
            with self.assertRaisesRegex(RuntimeError, "model limit"):
                self.ns["generate_quality_coding_response"]("task")

    def test_transport_sends_prompt_unchanged(self):
        client = Mock()
        client.chat.completions.create.return_value = types.SimpleNamespace(
            choices=[types.SimpleNamespace(finish_reason="stop",
                     message=types.SimpleNamespace(content="answer"))])
        self.ns.update({
            "OpenAICompatibleClient": Mock(return_value=client),
            "get_groq_model_candidates": lambda: ["openai/gpt-oss-120b"],
            "_GROQ_MODEL_GONE_MARKERS": (), "LAST_GROQ_MODEL": {},
        })
        prompt = "task\n" + "x" * 2500
        with patch.dict(os.environ, {"GROQ_API_KEY": "test", "GROQ_CODING_REQUEST_TOKEN_BUDGET": "7600"}):
            self.assertEqual(self.ns["generate_quality_coding_response"](prompt), "answer")
        self.assertEqual(client.chat.completions.create.call_args.kwargs["messages"][1]["content"], prompt)

    def test_ide_repairs_syntax_once(self):
        bad = {"title": "t", "summary": "s", "tests_summary": "", "files": [
            {"path": "app.py", "content": "def broken(:"}]}
        good = {**bad, "files": [{"path": "app.py", "content": "def work():\n    return 1\n"}]}
        generate = Mock(side_effect=[json.dumps(bad), json.dumps(good)])
        self.ns["generate_quality_coding_response"] = generate
        modules = {
            "agent_build": types.SimpleNamespace(_github_call=Mock(return_value={}),
                                                  parse_build_spec=lambda raw, **kw: json.loads(raw)),
            "coding_knowledge": types.SimpleNamespace(retrieve_knowledge_context=lambda *a: "reference"),
            "brain_ingestion": types.SimpleNamespace(retrieve_structured_brain_context=lambda *a: ""),
            "ide_workspace": types.SimpleNamespace(inspect_project=lambda files: {"diagnostics": []}),
        }
        request = types.SimpleNamespace(repository="owner/repo", task="write function",
                                        selected_path="app.py", current_file_content="",
                                        project_context="")
        with patch.dict(sys.modules, modules):
            result = asyncio.run(self.ns["ide_generate_code"](request, None))
        self.assertEqual(result["files"], good["files"])
        self.assertEqual(generate.call_count, 2)
        self.assertFalse(result["tests_executed"])

    def test_ide_does_not_accept_missing_files_on_repair(self):
        bad = {"title": "t", "summary": "s", "tests_summary": "", "files": [
            {"path": "app.py", "content": "def broken(:"},
            {"path": "other.py", "content": "x = 1"}]}
        incomplete = {**bad, "files": [{"path": "other.py", "content": "x = 1"}]}
        self.ns["generate_quality_coding_response"] = Mock(
            side_effect=[json.dumps(bad), json.dumps(incomplete)])
        modules = {
            "agent_build": types.SimpleNamespace(_github_call=Mock(return_value={}),
                                                  parse_build_spec=lambda raw, **kw: json.loads(raw)),
            "coding_knowledge": types.SimpleNamespace(retrieve_knowledge_context=lambda *a: ""),
            "brain_ingestion": types.SimpleNamespace(retrieve_structured_brain_context=lambda *a: ""),
            "ide_workspace": types.SimpleNamespace(inspect_project=lambda files: {"diagnostics": []}),
        }
        request = types.SimpleNamespace(repository="owner/repo", task="write function",
                                        selected_path="app.py", current_file_content="",
                                        project_context="")
        with patch.dict(sys.modules, modules):
            result = asyncio.run(self.ns["ide_generate_code"](request, None))
        self.assertEqual(result["files"], bad["files"])


if __name__ == "__main__":
    unittest.main()
