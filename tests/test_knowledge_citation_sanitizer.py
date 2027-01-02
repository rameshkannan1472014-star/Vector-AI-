import unittest

from build_quality import sanitize_task_analysis_knowledge


class KnowledgeCitationSanitizerTests(unittest.TestCase):
    def test_rejects_hallucinated_reference_without_discarding_acceptance_plan(self):
        analysis = {
            "requirements": [{"id": "R1", "requirement": "The application saves tasks persistently."}],
            "relevant_knowledge": [
                {"reference": "[ref-999] Invented PostgreSQL guide", "application": "Use it."},
                {"reference": "[ref-1] Real guide", "application": "Use the retrieved pattern."},
            ],
            "knowledge_gaps": [],
        }
        result = sanitize_task_analysis_knowledge(
            analysis, "[ref-1] Real guide", ""
        )
        self.assertEqual(result["requirements"], analysis["requirements"])
        self.assertEqual(len(result["relevant_knowledge"]), 1)
        self.assertEqual(result["relevant_knowledge"][0]["reference"], "[ref-1] Real guide")
        self.assertTrue(any("unsupported knowledge citation" in gap for gap in result["knowledge_gaps"]))

    def test_no_retrieval_does_not_block_task_analysis(self):
        analysis = {
            "requirements": [{"id": "R1", "requirement": "The page displays the requested content."}],
            "relevant_knowledge": [{"reference": "fabricated", "application": "not supported"}],
            "knowledge_gaps": [],
        }
        result = sanitize_task_analysis_knowledge(analysis, "", "")
        self.assertEqual(len(result["requirements"]), 1)
        self.assertEqual(result["relevant_knowledge"], [])
        self.assertTrue(result["knowledge_gaps"])

    def test_preserves_verified_references(self):
        analysis = {
            "requirements": [{"id": "R1", "requirement": "The page displays the requested content."}],
            "relevant_knowledge": [{"reference": "Real source", "application": "Use its guidance."}],
            "knowledge_gaps": [],
        }
        result = sanitize_task_analysis_knowledge(analysis, "Real source", "")
        self.assertEqual(result["relevant_knowledge"], analysis["relevant_knowledge"])
        self.assertEqual(result["knowledge_gaps"], [])


if __name__ == "__main__":
    unittest.main()
