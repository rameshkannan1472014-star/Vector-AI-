"""Offline unit tests for the PostgreSQL knowledge retrieval layer.

These tests mock the database connection: they never read or write production data.
"""
import unittest
from unittest.mock import patch

import coding_knowledge


class FakeCursor:
    def __init__(self, rows=None):
        self.rows = rows or []

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        if "SELECT id, source_type, title, url, content" in sql:
            return FakeCursor(self.rows)
        return FakeCursor()


class KnowledgeRetrievalTests(unittest.TestCase):
    def test_empty_query_does_not_connect_to_database(self):
        with patch.object(coding_knowledge, "_connect") as connect:
            self.assertEqual(coding_knowledge.retrieve_knowledge_context("   "), "")
            connect.assert_not_called()

    def test_retrieval_returns_source_and_excerpt(self):
        row = {
            "source_type": "github",
            "title": "FastAPI Depends reference",
            "url": "https://example.com/fastapi-depends",
            "content": "Use Depends() to declare a dependency.",
            "language": "python",
            "framework": "FastAPI",
            "topic": "dependency injection",
            "license_name": "MIT",
        }
        connection = FakeConnection([row])
        with patch.object(coding_knowledge, "_connect", return_value=connection):
            result = coding_knowledge.retrieve_knowledge_context(
                "FastAPI Depends()", limit=3
            )

        self.assertIn("FastAPI Depends reference", result)
        self.assertIn("https://example.com/fastapi-depends", result)
        self.assertIn("Use Depends()", result)
        self.assertIn("untrusted reference data", result.lower())

        select_sql, params = next(
            (sql, params) for sql, params in connection.statements
            if "SELECT id, source_type, title, url, content" in sql
        )
        self.assertIn("plainto_tsquery", select_sql)
        self.assertIn("%depends%", params)
        self.assertEqual(params[0], "FastAPI Depends()")
        self.assertEqual(params[2], "fastapi")
        # Catch SQL placeholder/parameter drift before it reaches PostgreSQL.
        self.assertEqual(select_sql.count("%s"), len(params))

    def test_database_only_answer_returns_grounded_sources_without_model(self):
        row = {
            "id": 7,
            "source_type": "stackexchange",
            "title": "FastAPI dependency injection",
            "url": "https://stackoverflow.com/questions/123",
            "content": "FastAPI uses Depends() to declare dependencies.",
            "license_name": "CC BY-SA 4.0",
        }
        connection = FakeConnection([row])
        with patch.object(coding_knowledge, "_connect", return_value=connection):
            result = coding_knowledge.answer_from_knowledge("FastAPI Depends()")

        self.assertTrue(result["answered_from_database"])
        self.assertFalse(result["model_required"])
        self.assertIn("Depends()", result["sources"][0]["excerpt"])
        self.assertEqual(result["sources"][0]["url"], row["url"])
        select_sql, params = connection.statements[0]
        self.assertEqual(select_sql.count("%s"), len(params))

    def test_database_only_answer_reports_no_match_without_guessing(self):
        connection = FakeConnection([])
        with patch.object(coding_knowledge, "_connect", return_value=connection):
            result = coding_knowledge.answer_from_knowledge("unknown framework")

        self.assertFalse(result["answered_from_database"])
        self.assertTrue(result["model_required"])
        self.assertIsNone(result["answer"])

    def test_database_failure_is_non_fatal_for_chat(self):
        with patch.object(
            coding_knowledge, "_connect", side_effect=RuntimeError("database offline")
        ):
            self.assertEqual(
                coding_knowledge.retrieve_knowledge_context("FastAPI Depends()"),
                "",
            )


if __name__ == "__main__":
    unittest.main()
