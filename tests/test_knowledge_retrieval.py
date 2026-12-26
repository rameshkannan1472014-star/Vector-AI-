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

    def test_database_only_answer_requires_strong_match_and_cites_source(self):
        row = {
            "source_type": "docs",
            "title": "FastAPI Depends dependency injection",
            "url": "https://fastapi.tiangolo.com/tutorial/dependencies/",
            "content": "FastAPI uses Depends() to declare and inject dependencies into path operations.",
            "language": "python",
            "framework": "FastAPI",
            "topic": "dependency injection",
            "license_name": "MIT",
        }
        connection = FakeConnection([row])
        with patch.object(coding_knowledge, "_connect", return_value=connection):
            answer = coding_knowledge.answer_from_knowledge("What is FastAPI Depends?")
        self.assertIn("FastAPI Depends dependency injection", answer)
        self.assertIn("https://fastapi.tiangolo.com/tutorial/dependencies/", answer)
        self.assertIn("no external AI request", answer)

    def test_database_only_answer_rejects_weak_match(self):
        row = {
            "title": "Python overview",
            "content": "Python is a programming language.",
            "url": "https://example.com/python",
            "language": "python",
            "framework": "",
            "topic": "overview",
            "license_name": "unknown",
        }
        with patch.object(coding_knowledge, "_connect", return_value=FakeConnection([row])):
            self.assertIsNone(coding_knowledge.answer_from_knowledge("Explain Kubernetes operators and distributed consensus"))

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
