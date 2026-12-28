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

    def test_semantic_and_lexical_results_are_combined(self):
        row = {
            "source_type": "docs",
            "title": "FastAPI Depends reference",
            "url": "https://docs.example/depends",
            "content": "Depends() injects dependencies into a path operation.",
            "language": "python",
            "framework": "FastAPI",
            "topic": "dependency injection",
            "license_name": "MIT",
        }
        connection = FakeConnection([row])
        semantic = (
            "SEMANTICALLY MATCHED APPROVED CODING KNOWLEDGE (pgvector):\n"
            "URL: https://semantic.example/async\nExcerpt: async database sessions"
        )
        with (
            patch.object(coding_knowledge, "_retrieve_vector_chunks", return_value=semantic),
            patch.object(coding_knowledge, "_connect", return_value=connection),
        ):
            result = coding_knowledge.retrieve_knowledge_context("FastAPI Depends()")
        self.assertIn("https://semantic.example/async", result)
        self.assertIn("https://docs.example/depends", result)
        self.assertIn("Depends() injects dependencies", result)

    def test_chunking_splits_at_actual_newlines(self):
        source = "A" * 350 + "\n" + "B" * 350
        chunks = coding_knowledge._split_into_chunks(source, chunk_chars=500, overlap=50)
        self.assertEqual(len(chunks[0]), 350)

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




    def test_chunking_preserves_content_across_overlaps(self):
        source = ("FastAPI dependency injection. " * 120)
        chunks = coding_knowledge._split_into_chunks(source, chunk_chars=500, overlap=60)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(0 < len(chunk) <= 500 for chunk in chunks))
        self.assertIn("FastAPI dependency injection", " ".join(chunks))

    def test_brain_schema_creates_all_keyless_knowledge_tables(self):
        connection = FakeConnection()
        coding_knowledge._ensure_brain_schema(connection)
        sql = "\\n".join(statement for statement, _ in connection.statements)
        for table in (
            "knowledge_sources",
            "programming_concepts",
            "code_examples",
            "error_solutions",
            "knowledge_relationships",
            "project_memory",
            "learning_feedback",
        ):
            self.assertIn("CREATE TABLE IF NOT EXISTS " + table, sql)
        self.assertIn("verification_status", sql)
        self.assertIn("approval_status", sql)

    def test_embedding_is_disabled_without_provider_key(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(coding_knowledge._embedding_config())
            self.assertIsNone(coding_knowledge._embedding_for_text("hello world"))


if __name__ == "__main__":
    unittest.main()
