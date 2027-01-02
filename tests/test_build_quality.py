import json
import unittest

from build_quality import (
    parse_task_analysis,
    parse_implementation_review,
    validate_task_analysis_knowledge,
    build_task_analysis_prompt,
    build_implementation_review_prompt,
)


class TaskQualityTests(unittest.TestCase):
    def setUp(self):
        self.analysis = {
            "task_type": "implementation",
            "summary": "A small feature",
            "requirements": [
                {"id": "R1", "requirement": "The application displays the saved item list."},
                {"id": "R2", "requirement": "The user can add a new item through the interface."},
            ],
            "implementation_plan": ["Add the UI and persistence logic."],
            "test_plan": ["Test adding and displaying items."],
            "relevant_knowledge": [],
            "knowledge_gaps": [],
        }
        self.files = [
            {"path": "src/app.js", "content": "function renderItems(items) { return items.map(item => item.name).join(', '); }\nfunction addItem(item) { items.push(item); }"},
            {"path": "tests/app.test.js", "content": "test('adds and displays items', () => { expect(addItem('A')).toBeTruthy(); });"},
        ]

    def test_task_analysis_requires_concrete_requirements(self):
        raw = json.dumps({
            "task_type": "implementation",
            "requirements": [{"id": "R1", "requirement": "The page displays the selected project name."}],
            "implementation_plan": ["Update the page."],
            "test_plan": ["Verify the selected name is rendered."],
        })
        parsed = parse_task_analysis(raw)
        self.assertEqual(len(parsed["requirements"]), 1)
        self.assertIn("selected project name", parsed["requirements"][0]["requirement"])

    def test_task_analysis_rejects_missing_requirements(self):
        with self.assertRaises(ValueError):
            parse_task_analysis('{"requirements": [], "implementation_plan": [], "test_plan": []}')

    def test_review_passes_only_with_exact_file_evidence_for_every_requirement(self):
        reviewed = {
            "verdict": "pass",
            "requirements": [
                {"requirement": self.analysis["requirements"][0]["requirement"], "status": "pass",
                 "files": ["src/app.js"], "evidence": "function renderItems(items) { return items.map(item => item.name).join(', '); }"},
                {"requirement": self.analysis["requirements"][1]["requirement"], "status": "pass",
                 "files": ["src/app.js"], "evidence": "function addItem(item) { items.push(item); }"},
            ],
            "tests_assessment": "A test file is present.",
            "blocking_risks": [],
            "summary": "Both requirements have source evidence.",
        }
        result = parse_implementation_review(json.dumps(reviewed), self.analysis, self.files)
        self.assertTrue(result["passed"])
        self.assertEqual(len(result["verified_requirements"]), 2)

    def test_review_rejects_placeholder_or_fabricated_evidence(self):
        reviewed = {
            "verdict": "pass",
            "requirements": [
                {"requirement": self.analysis["requirements"][0]["requirement"], "status": "pass",
                 "files": ["src/app.js"], "evidence": "This requirement is implemented in the application."},
                {"requirement": self.analysis["requirements"][1]["requirement"], "status": "pass",
                 "files": ["missing.js"], "evidence": "function addItem(item) { items.push(item); }"},
            ],
            "tests_assessment": "Looks good.",
            "blocking_risks": [],
            "summary": "Claimed complete.",
        }
        result = parse_implementation_review(json.dumps(reviewed), self.analysis, self.files)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["missing_requirements"]), 2)

    def test_functional_requirement_cannot_use_test_file_as_implementation_evidence(self):
        reviewed = {
            "verdict": "pass",
            "requirements": [
                {"requirement": self.analysis["requirements"][0]["requirement"], "status": "pass",
                 "files": ["tests/app.test.js"], "evidence": "test('adds and displays items', () => { expect(addItem('A')).toBeTruthy(); });"},
                {"requirement": self.analysis["requirements"][1]["requirement"], "status": "pass",
                 "files": ["src/app.js"], "evidence": "function addItem(item) { items.push(item); }"},
            ],
            "tests_assessment": "Tests exist.",
            "blocking_risks": [],
            "summary": "A functional requirement was incorrectly backed by a test.",
        }
        result = parse_implementation_review(json.dumps(reviewed), self.analysis, self.files)
        self.assertFalse(result["passed"])
        self.assertTrue(result["missing_requirements"])

    def test_task_analysis_rejects_fabricated_knowledge_reference(self):
        analysis = {
            "requirements": [{"id": "R1", "requirement": "The page displays the selected project name."}],
            "relevant_knowledge": [{"reference": "[ref-999] Invented guide", "application": "Use it."}],
        }
        with self.assertRaises(ValueError):
            validate_task_analysis_knowledge(analysis, "[ref-1] Real guide", "concept #4: state validation")

    def test_task_analysis_accepts_exact_retrieved_knowledge_reference(self):
        analysis = {
            "requirements": [{"id": "R1", "requirement": "The page displays the selected project name."}],
            "relevant_knowledge": [{"reference": "[ref-1] Real guide", "application": "Use its redirect guidance."}],
        }
        validate_task_analysis_knowledge(analysis, "[ref-1] Real guide", "")

    def test_review_rejects_declared_blocking_risks(self):
        reviewed = {
            "verdict": "pass",
            "requirements": [
                {"requirement": self.analysis["requirements"][0]["requirement"], "status": "pass",
                 "files": ["src/app.js"], "evidence": "function renderItems(items) { return items.map(item => item.name).join(', '); }"},
                {"requirement": self.analysis["requirements"][1]["requirement"], "status": "pass",
                 "files": ["src/app.js"], "evidence": "function addItem(item) { items.push(item); }"},
            ],
            "tests_assessment": "Looks good.",
            "blocking_risks": ["The UI does not persist the added item."],
            "summary": "There is a blocking issue.",
        }
        result = parse_implementation_review(json.dumps(reviewed), self.analysis, self.files)
        self.assertFalse(result["passed"])
        self.assertTrue(result["risks"])

    def test_review_rejects_any_unverified_requirement(self):
        reviewed = {
            "verdict": "pass",
            "requirements": [
                {"requirement": self.analysis["requirements"][0]["requirement"], "status": "pass",
                 "files": ["src/app.js"], "evidence": "function renderItems(items) { return items.map(item => item.name).join(', '); }"},
            ],
            "tests_assessment": "Looks good.",
            "blocking_risks": [],
            "summary": "One requirement omitted.",
        }
        result = parse_implementation_review(json.dumps(reviewed), self.analysis, self.files)
        self.assertFalse(result["passed"])
        self.assertTrue(result["missing_requirements"])

    def test_prompts_include_task_repository_and_knowledge_context(self):
        prompt = build_task_analysis_prompt(
            "Fix the login redirect", "owner/repo", "src/login.py",
            "[ref-1] OAuth redirect guide", "concept #4: state validation"
        )
        self.assertIn("Fix the login redirect", prompt)
        self.assertIn("OAuth redirect guide", prompt)
        review = build_implementation_review_prompt("Fix the login redirect", self.analysis, self.files)
        self.assertIn("src/app.js", review)
        self.assertIn("ORIGINAL USER TASK", review)


if __name__ == "__main__":
    unittest.main()



class ExplicitAcceptanceFallbackTests(unittest.TestCase):
    def test_recovers_requirements_from_numbered_user_task_when_model_omits_them(self):
        raw = json.dumps({"task_type": "implementation", "summary": "Build the requested task manager.", "requirements": [], "implementation_plan": ["Implement the task manager UI."], "test_plan": ["Test task creation and persistence."]})
        task = "Build a complete Task Manager application.\nRequired functionality\n1. Add tasks with a title and description.\n2. Edit and delete existing tasks.\n3. Mark tasks as completed or active.\n4. Filter tasks by All, Active, and Completed.\n5. Search tasks by title or description."
        result = parse_task_analysis(raw, task=task)
        self.assertEqual(len(result["requirements"]), 5)
        self.assertIn("Add tasks with a title and description.", [item["requirement"] for item in result["requirements"]])

    def test_does_not_invent_requirements_for_unstructured_vague_task(self):
        raw = json.dumps({"summary": "Do the thing", "requirements": []})
        with self.assertRaisesRegex(ValueError, "no explicit numbered or bulleted"):
            parse_task_analysis(raw, task="Make it better.")
