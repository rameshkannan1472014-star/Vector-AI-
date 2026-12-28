import unittest
from unittest.mock import patch

from collectors import freecodecamp_collector as collector


class FreeCodeCampCollectorTests(unittest.TestCase):
    def test_parse_courses_extracts_only_official_learn_links(self):
        readme = """
## Certifications
- [Responsive Web Design](https://www.freecodecamp.org/learn/responsive-web-design-v9/)
- [JavaScript](https://www.freecodecamp.org/learn/javascript-v9/)
- [External course](https://example.com/course)
- [Responsive Web Design](https://www.freecodecamp.org/learn/responsive-web-design-v9/)
"""
        courses = collector.parse_courses(readme)
        self.assertEqual(
            courses,
            [
                {
                    "title": "Responsive Web Design",
                    "url": "https://www.freecodecamp.org/learn/responsive-web-design-v9/",
                },
                {
                    "title": "JavaScript",
                    "url": "https://www.freecodecamp.org/learn/javascript-v9/",
                },
            ],
        )

    def test_document_is_metadata_only_and_attributed(self):
        document = collector.build_document(
            {
                "title": "Python",
                "url": "https://www.freecodecamp.org/learn/python-v9/",
            }
        )
        self.assertEqual(document["source_type"], "freecodecamp")
        self.assertEqual(document["permission_status"], "approved")
        self.assertIn("freeCodeCamp.org", document["content"])
        self.assertIn("metadata", document["content"].lower())
        self.assertIn("does not contain freeCodeCamp lesson text", document["content"])
        self.assertEqual(
            document["license_name"],
            "Metadata-only index; curriculum lesson content not copied",
        )

    def test_main_ingests_parsed_courses(self):
        courses = [
            {"title": "Python", "url": "https://www.freecodecamp.org/learn/python-v9/"},
            {"title": "JavaScript", "url": "https://www.freecodecamp.org/learn/javascript-v9/"},
        ]
        with (
            patch.object(collector, "COLLECTOR_KEY", "test-key"),
            patch.object(collector, "INGEST_URL", "https://example.test/ingest"),
            patch.object(collector, "get_bytes", return_value=b"# README"),
            patch.object(collector, "parse_courses", return_value=courses),
            patch.object(collector, "send_document", return_value=True) as send,
        ):
            self.assertEqual(collector.main(), 0)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(
            [call.args[0]["source_type"] for call in send.call_args_list],
            ["freecodecamp", "freecodecamp"],
        )

    def test_missing_key_is_fatal(self):
        with patch.object(collector, "COLLECTOR_KEY", ""):
            self.assertEqual(collector.main(), 2)

    def test_no_courses_does_not_claim_success(self):
        with (
            patch.object(collector, "COLLECTOR_KEY", "test-key"),
            patch.object(collector, "INGEST_URL", "https://example.test/ingest"),
            patch.object(collector, "get_bytes", return_value=b"# no course links"),
        ):
            self.assertEqual(collector.main(), 1)


if __name__ == "__main__":
    unittest.main()
