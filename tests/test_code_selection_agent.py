"""Offline tests for Vector's API-free PostgreSQL code selection agent."""
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import code_selection_agent


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        return FakeCursor(self.rows)


class CodeSelectionAgentTests(unittest.TestCase):
    def test_terms_keep_identifiers_and_remove_task_words(self):
        self.assertEqual(
            code_selection_agent._terms("Build a FastAPI Depends() endpoint"),
            ["fastapi", "depends"],
        )

    def test_selects_and_ranks_database_examples_without_model_api(self):
        rows = [
            {
                "id": 7,
                "title": "FastAPI dependency injection with Depends",
                "language": "python",
                "framework": "FastAPI",
                "topic": "dependency injection",
                "code": "from fastapi import Depends\n\ndef endpoint(db=Depends(get_db)):\n    return db",
                "explanation": "Inject a database dependency.",
                "source_url": "https://fastapi.tiangolo.com/tutorial/dependencies/",
                "license_name": "MIT",
                "verification_status": "unverified",
            },
            {
                "id": 8,
                "title": "Unrelated CSS layout",
                "language": "css",
                "framework": "",
                "topic": "layout",
                "code": ".card { display: grid; }",
                "explanation": "A CSS grid example.",
                "source_url": "https://example.com/css",
                "license_name": "MIT",
                "verification_status": "unverified",
            },
        ]
        connection = FakeConnection(rows)
        with patch.object(code_selection_agent, "_connect", return_value=connection), patch.object(code_selection_agent, "_ensure_schema"):
            result = code_selection_agent.select_code_examples(
                "FastAPI Depends database dependency",
                language="python",
                framework="FastAPI",
                limit=3,
            )

        self.assertFalse(result["external_ai_api_used"])
        self.assertFalse(result["code_generated_by_model"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["selected"][0]["id"], 7)
        self.assertIn("Depends(get_db)", result["selected"][0]["code"])
        self.assertEqual(result["selected"][0]["verification_status"], "unverified")
        sql, params = connection.statements[0]
        self.assertIn("FROM code_examples", sql)
        self.assertEqual(sql.count("%s"), len(params))

    def test_empty_terms_do_not_connect_to_database(self):
        with patch.object(code_selection_agent, "_connect") as connect:
            result = code_selection_agent.select_code_examples("build app")
        self.assertEqual(result["count"], 0)
        connect.assert_not_called()

    def test_duplicate_code_is_removed(self):
        row = {
            "id": 1, "title": "Python example", "language": "python",
            "framework": "", "topic": "example", "code": "print('hello')",
            "explanation": "", "source_url": "https://example.com",
            "license_name": "MIT", "verification_status": "unverified",
        }
        with patch.object(
            code_selection_agent, "_connect",
            return_value=FakeConnection([row, {**row, "id": 2}]),
        ), patch.object(code_selection_agent, "_ensure_schema"):
            result = code_selection_agent.select_code_examples("Python example")
        self.assertEqual(result["count"], 1)

    def test_database_failure_is_reported_without_external_fallback(self):
        with patch.object(
            code_selection_agent, "_connect",
            side_effect=RuntimeError("database offline"),
        ):
            with self.assertRaises(HTTPException) as raised:
                code_selection_agent.select_code_examples("FastAPI Depends")
        self.assertEqual(raised.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
