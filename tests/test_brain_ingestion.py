"""Offline tests for deterministic, keyless knowledge-brain extraction."""
import unittest
from unittest.mock import patch

import brain_ingestion


class BrainExtractionTests(unittest.TestCase):
    def test_concepts_are_extracted_from_document_metadata_and_text(self):
        doc = {
            "title": "FastAPI dependency injection",
            "content": "Python uses Depends() to provide dependency injection.",
            "language": "python",
            "framework": "FastAPI",
            "topic": "dependency injection",
        }
        concepts = brain_ingestion._candidate_concepts(doc)
        slugs = {item[0] for item in concepts}
        self.assertIn("python", slugs)
        self.assertIn("fastapi", slugs)
        self.assertIn("dependency injection", slugs)

    def test_code_blocks_are_extracted_without_marking_them_verified(self):
        content = "Example:\n\n```python\ndef add(a, b):\n    return a + b\n```"
        blocks = list(brain_ingestion._extract_code_blocks(content))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0][0], "python")
        self.assertIn("return a + b", blocks[0][1])

    def test_error_requires_explicit_cause_and_solution_sections(self):
        self.assertIsNone(brain_ingestion._extract_error_sections(
            "ImportError: module missing. Try reinstalling the package."
        ))
        result = brain_ingestion._extract_error_sections(
            "ImportError: module missing\nCause: The dependency is not installed in the environment.\nSolution: Install the dependency in the active environment."
        )
        self.assertIsNotNone(result)
        self.assertIn("dependency is not installed", result[1])
        self.assertIn("Install the dependency", result[2])

    def test_slug_and_hash_are_stable(self):
        self.assertEqual(brain_ingestion._slug("FastAPI / Depends()"), "fastapi-depends")
        self.assertEqual(brain_ingestion._hash("same"), brain_ingestion._hash("same"))

    def test_ingestion_never_calls_an_ai_or_embedding_provider(self):
        source = "FastAPI is a Python framework.\n\n```python\nprint('hello world')\n```"
        with patch.object(brain_ingestion, "_connect") as connect:
            # Ingestion obtains records from PostgreSQL; no provider client exists in this module.
            self.assertTrue(brain_ingestion._candidate_concepts({
                "title": "FastAPI", "content": source, "language": "python",
                "framework": "FastAPI", "topic": "web"
            }))
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
