"""Offline tests for Stack Exchange knowledge collection."""
import unittest

from collectors.stackexchange_collector import (
    attribution,
    html_to_text,
    license_is_allowed,
    make_document,
)


class StackExchangeCollectorTests(unittest.TestCase):
    def test_html_conversion_preserves_code_and_paragraphs(self):
        text = html_to_text("<p>Use <code>Depends()</code>.</p><pre><code>x = 1</code></pre>")
        self.assertIn("Depends()", text)
        self.assertIn("x = 1", text)

    def test_only_supported_cc_by_sa_licenses_are_accepted(self):
        self.assertTrue(license_is_allowed("CC BY-SA 4.0"))
        self.assertFalse(license_is_allowed("MIT"))
        self.assertFalse(license_is_allowed(""))

    def test_question_document_keeps_attribution_and_license(self):
        item = {
            "content_license": "CC BY-SA 4.0",
            "body": "<p>This is a sufficiently long technical question body.</p>",
            "title": "How do I use FastAPI Depends?",
            "link": "https://stackoverflow.com/questions/123/example",
            "tags": ["python", "fastapi"],
            "owner": {
                "display_name": "Example author",
                "link": "https://stackoverflow.com/users/42/example",
            },
        }
        doc = make_document(item, "question")
        self.assertEqual(doc["source_type"], "stackexchange")
        self.assertEqual(doc["license_name"], "CC BY-SA 4.0")
        self.assertIn("Example author", doc["content"])
        self.assertIn("creativecommons.org/licenses/by-sa/4.0", doc["content"])
        self.assertIn(item["link"], doc["content"])

    def test_unlicensed_item_is_not_ingested(self):
        item = {
            "content_license": "unknown",
            "body": "<p>This is a sufficiently long technical question body.</p>",
            "title": "Question",
            "link": "https://stackoverflow.com/questions/123/example",
        }
        self.assertIsNone(make_document(item, "question"))

    def test_attribution_includes_author_and_source(self):
        result = attribution(
            {"display_name": "A", "link": "https://stackoverflow.com/users/1/a"},
            "https://stackoverflow.com/a/123",
            "CC BY-SA 4.0",
        )
        self.assertIn("A", result)
        self.assertIn("https://stackoverflow.com/a/123", result)


if __name__ == "__main__":
    unittest.main()
