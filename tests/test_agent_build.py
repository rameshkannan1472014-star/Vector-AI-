"""Offline tests for the GitHub-backed build proposal workflow."""
import json
import unittest

from unittest.mock import patch
from agent_build import task_manager_implementation_contract, build_spec_repair_prompt, parse_build_spec, parse_build_file_plan, extract_completed_file_content, is_chat_build_request, extract_repository_from_context, extract_repository_from_prompt, validate_generated_files, _git_auth_environment, _parse_git_tree_blob_shas, run_isolated_project_checks


class AgentBuildSpecTests(unittest.TestCase):
    @patch("agent_build._github_call")
    def test_execution_runner_refuses_private_repositories(self, github_call):
        github_call.return_value = {"private": True}
        result = run_isolated_project_checks("octocat/private-demo", "main", "test-token")
        self.assertEqual(result["status"], "unsupported_private")
        self.assertEqual(github_call.call_count, 1)

    @patch("agent_build._github_call")
    def test_execution_runner_refuses_repositories_owned_by_another_account(self, github_call):
        github_call.side_effect = [{"private": False}, {"login": "rameshkannan1472014-star"}]
        result = run_isolated_project_checks("octocat/public-demo", "main", "test-token")
        self.assertEqual(result["status"], "unsupported_owner")
        self.assertEqual(github_call.call_count, 2)


    def test_detects_build_request_with_pull_request_delivery(self):
        prompt = "Build a calculator web app. Create a new GitHub branch and submit a pull request."
        self.assertTrue(is_chat_build_request(prompt))

    def test_does_not_route_regular_chat_to_build_agent(self):
        self.assertFalse(is_chat_build_request("Explain how a calculator works."))

    def test_extracts_selected_repository_from_context(self):
        context = "Project: Demo\nCURRENT_REPO: rameshkannan1472014-star/Vector-AI- - use this repo"
        self.assertEqual(
            extract_repository_from_context(context),
            "rameshkannan1472014-star/Vector-AI-",
        )

    def test_requires_selected_repository_context(self):
        self.assertEqual(extract_repository_from_context("No repository selected"), "")

    def test_context_repository_strips_sentence_punctuation(self):
        self.assertEqual(
            extract_repository_from_context("CURRENT_REPO: rameshkannan1472014-star/short."),
            "rameshkannan1472014-star/short",
        )

    def test_prompt_repository_strips_sentence_punctuation(self):
        self.assertEqual(
            extract_repository_from_prompt("Fix the bug in rameshkannan1472014-star/short."),
            "rameshkannan1472014-star/short",
        )

    def test_markdown_github_url_extracts_clean_repository(self):
        self.assertEqual(
            extract_repository_from_prompt("Use [the repo](https://github.com/rameshkannan1472014-star/short/) please."),
            "rameshkannan1472014-star/short",
        )


    def test_extracts_explicit_repository_from_prompt(self):
        self.assertEqual(
            extract_repository_from_prompt("Build a dashboard in rameshkannan1472014-star/Vector-AI- and open a PR"),
            "rameshkannan1472014-star/Vector-AI-",
        )

    def test_extracts_repository_from_github_url(self):
        self.assertEqual(
            extract_repository_from_prompt("Work in https://github.com/octocat/hello-world.git"),
            "octocat/hello-world",
        )

    def test_does_not_guess_when_multiple_repositories_are_mentioned(self):
        self.assertEqual(
            extract_repository_from_prompt("Compare octocat/one with octocat/two and build a site"),
            "",
        )

    def test_does_not_treat_typescript_interface_path_as_repository(self):
        self.assertEqual(
            extract_repository_from_prompt(
                "Build a TypeScript app with proper interfaces/types, tests, and responsive CSS."
            ),
            "",
        )

    def test_returns_empty_when_no_repository_is_named(self):
        self.assertEqual(extract_repository_from_prompt("Build a calculator and open a PR"), "")


    def test_routes_code_task_from_chat_when_exact_repository_is_named(self):
        self.assertTrue(is_chat_build_request("Fix the login bug in octocat/demo"))

    def test_does_not_route_build_without_an_explicit_repository(self):
        self.assertFalse(is_chat_build_request("Build a calculator web app"))

    def test_parses_git_tree_blob_shas(self):
        output = (
            "100644 blob abc123\tREADME.md\n"
            "100644 blob def456\ttest/html.test.js\n"
            "040000 tree 987654\tsrc\n"
        )
        self.assertEqual(
            _parse_git_tree_blob_shas(output),
            {"README.md": "abc123", "test/html.test.js": "def456"},
        )

    def test_git_fallback_uses_auth_header_without_embedding_token_in_url(self):
        token = "test-token-not-real"
        env = _git_auth_environment(token)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "http.https://github.com/.extraheader")
        self.assertTrue(env["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic "))
        self.assertNotIn(token, env["GIT_CONFIG_VALUE_0"])

    def test_preflight_accepts_valid_python_and_json(self):
        result = validate_generated_files([
            {"path": "app.py", "content": "def add(a, b):\n    return a + b\n"},
            {"path": "settings.json", "content": "{\"enabled\": true}"},
        ])
        self.assertTrue(result["passed"])
        self.assertEqual(len(result["errors"]), 0)

    def test_preflight_rejects_invalid_python(self):
        result = validate_generated_files([{"path": "app.py", "content": "def broken(:\n  pass"}])
        self.assertFalse(result["passed"])
        self.assertIn("app.py", result["errors"][0])

    def test_preflight_rejects_invalid_json(self):
        result = validate_generated_files([{"path": "settings.json", "content": "{bad json}"}])
        self.assertFalse(result["passed"])


    def test_first_pass_task_manager_contract_requires_real_browser_features(self):
        contract = task_manager_implementation_contract(
            "Build a complete TypeScript Task Manager with CRUD, completion, filters, search, localStorage and responsive UI."
        )
        for requirement in ("typed TypeScript Task model", "All/Active/Completed", "localStorage",
                            "semantic HTML page", "responsive CSS", "@media", "DOM event wiring",
                            "compiled JavaScript output", "not a generic CRUD/data repository"):
            self.assertIn(requirement, contract)

    def test_first_pass_task_manager_contract_is_not_added_to_unrelated_tasks(self):
        self.assertEqual(task_manager_implementation_contract("Build a weather dashboard."), "")

    def test_default_task_manager_file_plan_contains_required_browser_artifacts(self):
        from agent_build import default_task_manager_file_plan, validate_task_manager_file_plan
        plan = default_task_manager_file_plan()
        validate_task_manager_file_plan(plan, "Build a complete TypeScript Task Manager web application.")
        paths = {item["path"] for item in plan["files"]}
        self.assertIn("task-manager/src/app.ts", paths)
        self.assertIn("task-manager/index.html", paths)
        self.assertIn("task-manager/src/styles.css", paths)
        self.assertIn("task-manager/tests/app.test.ts", paths)

    def test_task_manager_file_plan_rejects_documentation_only_plan(self):
        from agent_build import validate_task_manager_file_plan
        with self.assertRaisesRegex(ValueError, "production TypeScript application module"):
            validate_task_manager_file_plan(
                {"files": [{"path": "README.md", "purpose": "Document the app"}]},
                "Build a TypeScript Task Manager application.",
            )

    def test_task_manager_file_plan_requires_html_and_responsive_css(self):
        from agent_build import validate_task_manager_file_plan
        plan = {"files": [
            {"path": "src/app.ts", "purpose": "Task Manager app"},
            {"path": "README.md", "purpose": "Documentation"},
        ]}
        with self.assertRaisesRegex(ValueError, "HTML browser entry page"):
            validate_task_manager_file_plan(plan, "Build a TypeScript Task Manager.")

    def test_repair_prompt_explains_documentation_only_coverage_failure(self):
        prompt = build_spec_repair_prompt(
            "octocat/demo",
            "Implement a real theme toggle in the website.",
            "EXISTING FILE: index.html\\n<button id='theme-toggle'>Theme</button>",
            "Implementation coverage failed: generated files contain documentation only.",
            "Relevant CSS and JavaScript references.",
            "Structured theme implementation guidance.",
        )
        self.assertIn("documentation only", prompt)
        self.assertIn("ORIGINAL USER TASK", prompt)
        self.assertIn("EXISTING REPOSITORY SOURCE SNAPSHOT", prompt)
        self.assertIn("actual application source", prompt)
        self.assertIn("octocat/demo", prompt)
        self.assertIn("POSTGRESQL CODING KNOWLEDGE", prompt)

    def test_repair_prompt_requires_real_files_and_blocks_placeholders(self):
        prompt = build_spec_repair_prompt("octocat/demo", "Build a website.", "", "No source file generated.")
        self.assertIn("at least one real file", prompt)
        self.assertIn("no-change placeholders", prompt)
        self.assertIn("README-only output", prompt)


    def test_parses_bounded_file_plan(self):
        result = parse_build_file_plan(json.dumps({"title":"App","files":[{"path":"src/app.ts","purpose":"Main app"}]}))
        self.assertEqual(result["files"][0]["path"], "src/app.ts")

    def test_rejects_unsafe_file_plan_path(self):
        with self.assertRaisesRegex(ValueError, "unsafe path"):
            parse_build_file_plan(json.dumps({"files":[{"path":"../secret","purpose":"bad"}]}))

    def test_file_plan_error_identifies_protected_path(self):
        with self.assertRaisesRegex(ValueError, "protected path: .env"):
            parse_build_file_plan(json.dumps({"files":[{"path":".env","purpose":"configuration"}]}))

    def test_build_spec_error_identifies_protected_path(self):
        spec = {"title":"App update","summary":"Implement app behavior","files":[
            {"path":"secrets.json","content":"{}"}
        ]}
        with self.assertRaisesRegex(ValueError, "protected path: secrets.json"):
            parse_build_spec(json.dumps(spec), task_context="Implement an application feature.")

    def test_repair_prompt_explicitly_excludes_protected_paths(self):
        prompt = build_spec_repair_prompt(
            "octocat/demo", "Implement a website feature.", "",
            "The build attempted to modify a protected path: .env. Do not generate or modify this path."
        )
        self.assertIn("Never include .env files", prompt)
        self.assertIn("omit that path entirely", prompt)
        self.assertIn("protected path: .env", prompt)

    def test_requires_file_completion_marker(self):
        with self.assertRaisesRegex(ValueError, "cut off"):
            extract_completed_file_content("const app = true;")

    def test_extracts_completed_file_and_strips_fence(self):
        result = extract_completed_file_content("```ts\nconst app = true;\n```\n<<<VECTOR_FILE_COMPLETE>>>")
        self.assertEqual(result, "const app = true;")

    def test_rejects_truncated_json_without_partial_files(self):
        raw = '{"title":"Partial build","files":[{"path":"app.js","content":"const x = 1;'
        with self.assertRaisesRegex(ValueError, "incomplete or invalid JSON"):
            parse_build_spec(raw)

    def test_accepts_json_with_trailing_model_explanation(self):
        raw = '{"title":"Build","files":[{"path":"app.js","content":"const x = 1;"}]}\nCompleted.'
        result = parse_build_spec(raw)
        self.assertEqual(result["files"][0]["path"], "app.js")

    def test_parses_plain_json(self):
        result = parse_build_spec(json.dumps({
            "title": "Add calculator",
            "summary": "A small calculator",
            "files": [{"path": "src/calculator.py", "content": "def add(a, b): return a + b"}],
        }))
        self.assertEqual(result["files"][0]["path"], "src/calculator.py")
        self.assertEqual(result["title"], "Add calculator")

    def test_parses_fenced_json(self):
        raw = ' ```json\n{"files":[{"path":"main.py","content":"print(1)"}]}\n``` '
        result = parse_build_spec(raw)
        self.assertEqual(result["files"][0]["path"], "main.py")

    def test_parses_json_after_preamble_with_braces(self):
        raw = 'Here is the result format: {"example": true}\nActual build:\n{"files":[{"path":"main.py","content":"print(1)"}]}'
        result = parse_build_spec(raw)
        self.assertEqual(result["files"][0]["path"], "main.py")

    def test_parses_json_with_braces_inside_file_content(self):
        raw = json.dumps({"files":[{"path":"main.py","content":"data = {'x': 1}"}]})
        result = parse_build_spec(raw)
        self.assertEqual(result["files"][0]["content"], "data = {'x': 1}")

    def test_reports_truncated_json_without_uploading(self):
        with self.assertRaisesRegex(ValueError, "incomplete or invalid JSON"):
            parse_build_spec('{"files":[{"path":"main.py","content":"print(1)"')

    def test_rejects_path_traversal(self):
        with self.assertRaisesRegex(ValueError, "unsafe"):
            parse_build_spec(json.dumps({"files":[{"path":"../secret.txt","content":"x"}]}))

    def test_rejects_environment_files(self):
        with self.assertRaisesRegex(ValueError, "protected"):
            parse_build_spec(json.dumps({"files":[{"path":".env.production","content":"x"}]}))

    def test_rejects_workflow_modification(self):
        with self.assertRaisesRegex(ValueError, "protected"):
            parse_build_spec(json.dumps({"files":[{"path":".github/workflows/ci.yml","content":"x"}]}))

    def test_rejects_duplicate_paths(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            parse_build_spec(json.dumps({"files":[
                {"path":"main.py","content":"x"},
                {"path":"main.py","content":"y"},
            ]}))

    def test_rejects_readme_only_application_build(self):
        raw = json.dumps({
            "title": "Build ProjectFlow Task Manager",
            "summary": "Implement a complete Express and SQLite task manager with CRUD APIs.",
            "files": [{"path": "README.md", "content": "# ProjectFlow\\nTask manager documentation."}],
        })
        with self.assertRaisesRegex(ValueError, "documentation only"):
            parse_build_spec(raw)

    def test_rejects_no_changes_placeholder_for_application_task(self):
        raw = json.dumps({
            "title": "No code changes required",
            "summary": "The existing implementation already meets the specifications.",
            "files": [{
                "path": "README_NO_CHANGES.md",
                "content": "# No Changes Required\\nNo source files were modified."
            }],
        })
        task = (
            "Build a complete Task Manager web application using Node.js, Express and SQLite. "
            "Implement CRUD, search, filtering, pagination, validation, persistence and tests. "
            "Include a README as one deliverable."
        )
        with self.assertRaisesRegex(ValueError, "no-change claim or placeholder content|documentation only"):
            parse_build_spec(raw, task_context=task)

    def test_rejects_no_changes_needed_placeholder_without_task_context(self):
        raw = json.dumps({
            "title": "No code changes required",
            "summary": "The existing implementation already meets the specified requirements.",
            "files": [{
                "path": "NO_CHANGES_NEEDED.md",
                "content": "# No Changes Needed\\nNo source files were modified."
            }],
        })
        with self.assertRaisesRegex(ValueError, "no-change claim or placeholder content"):
            parse_build_spec(raw)

    def test_rejects_placeholder_content_disguised_as_source_file(self):
        raw = json.dumps({
            "title": "No code changes required",
            "summary": "The existing project already satisfies the described requirements.",
            "files": [{
                "path": "src/placeholder.ts",
                "content": "// Placeholder file added to satisfy the response format.\\n"
                           "// No functional changes are made in this file."
            }],
        })
        task = (
            "Implement a real light/dark theme toggle in the existing website. "
            "Persist the selected theme in localStorage and restore it after reload."
        )
        with self.assertRaisesRegex(ValueError, "no-change claim or placeholder content"):
            parse_build_spec(raw, task_context=task)

    def test_rejects_no_change_claim_even_with_source_extension(self):
        raw = json.dumps({
            "title": "No changes required",
            "summary": "The existing project already implements the requested feature.",
            "files": [{"path": "src/app.js", "content": "export const unchanged = true;"}],
        })
        task = "Implement a real theme toggle in the website."
        with self.assertRaisesRegex(ValueError, "no-change claim or placeholder content"):
            parse_build_spec(raw, task_context=task)

    def test_accepts_application_build_with_source_files(self):
        raw = json.dumps({
            "title": "Build ProjectFlow Task Manager",
            "summary": "Implement the task manager API.",
            "files": [
                {"path": "package.json", "content": '{"scripts":{"test":"node --test"}}'},
                {"path": "server.js", "content": "const express = require('express');"},
            ],
        })
        result = parse_build_spec(raw)
        self.assertEqual(len(result["files"]), 2)

    def test_allows_explicit_documentation_only_task(self):
        raw = json.dumps({
            "title": "Update README documentation",
            "summary": "Improve the user guide and setup documentation.",
            "files": [{"path": "README.md", "content": "# Setup\\nUpdated instructions."}],
        })
        result = parse_build_spec(raw)
        self.assertEqual(result["files"][0]["path"], "README.md")

    def test_rejects_readme_and_test_file_only_for_typescript_application(self):
        raw = json.dumps({
            "title": "Friendly Guide and Tests for Short",
            "summary": "Updated the project guide and added calculator tests.",
            "files": [
                {"path": "README.md", "content": "# Guide\nUpdated project guide."},
                {"path": "test_cac.py", "content": "def test_add():\n    assert 1 + 1 == 2\n"},
            ],
        })
        task = (
            "Build a complete TypeScript Task Manager web application in the repository. "
            "Allow users to add, edit, complete, delete, and filter tasks."
        )
        with self.assertRaisesRegex(ValueError, "no production application source|explicitly requested typescript"):
            parse_build_spec(raw, task_context=task)

    def test_rejects_wrong_language_production_source_for_typescript_task(self):
        raw = json.dumps({
            "title": "Build task manager",
            "summary": "Implemented a Python task manager.",
            "files": [{"path": "app.py", "content": "def add_task(title):\n    return title\n"}],
        })
        task = "Build a TypeScript application module."
        with self.assertRaisesRegex(ValueError, "explicitly requested typescript"):
            parse_build_spec(raw, task_context=task)

    def test_accepts_typescript_production_source_for_typescript_task(self):
        raw = json.dumps({
            "title": "Build task manager",
            "summary": "Implemented task creation in TypeScript.",
            "files": [
                {"path": "src/tasks.ts", "content": "export type Task = { id: string; title: string; done: boolean };"},
                {"path": "src/tasks.test.ts", "content": "import { describe, it } from 'node:test';"},
            ],
        })
        task = "Build a TypeScript application module."
        result = parse_build_spec(raw, task_context=task)
        self.assertEqual(result["files"][0]["path"], "src/tasks.ts")

    def test_rejects_empty_or_missing_files(self):
        with self.assertRaisesRegex(ValueError, "did not provide"):
            parse_build_spec('{"files":[]}')

    def test_rejects_oversized_file(self):
        with self.assertRaisesRegex(ValueError, "size limit"):
            parse_build_spec(json.dumps({"files":[{"path":"big.txt","content":"x"*100001}]}))


    @patch("agent_build._github_call")
    def test_publish_gate_rejects_wrong_language_before_creating_branch(self, github_call):
        raw = json.dumps({
            "title": "Build TypeScript Task Manager",
            "summary": "A Python implementation of a task manager.",
            "files": [
                {"path": "friendly_bot.py", "content": "def reply(message):\\n    return 'hello'\\n"},
                {"path": "test_friendly_bot.py", "content": "def test_reply():\\n    assert True\\n"},
            ],
        })
        # Simulate a caller that parsed the response without passing the task.
        spec = parse_build_spec(raw)
        with self.assertRaisesRegex(ValueError, "original task explicitly requested typescript"):
            from agent_build import publish_build_as_pull_request
            publish_build_as_pull_request(
                "octocat/demo",
                "main",
                spec,
                "test-token",
                task_context="Build a complete TypeScript Task Manager web application.",
            )
        github_call.assert_not_called()


    def test_task_manager_gate_rejects_python_chatbot_and_missing_browser_artifacts(self):
        files = [
            {"path": "assistant.ts", "content": "export function reply(message: string): string { return 'hello'; } document.querySelector('form')?.addEventListener('submit', () => {});"},
            {"path": "tests/assistant.test.ts", "content": "describe('reply', () => {});"},
        ]
        task = (
            "Build a complete TypeScript Task Manager web application with create/edit/delete tasks, "
            "completion state, status filters, search, localStorage persistence, a user interface, "
            "responsive styling and automated tests."
        )
        from agent_build import validate_task_implementation_coverage
        with self.assertRaisesRegex(ValueError, "requires a production TypeScript module"):
            validate_task_implementation_coverage("Friendly Plain Text Chat Assistant", "An unrelated TypeScript chat helper", files, task)

    def test_publish_gate_rejects_task_manager_chatbot_before_creating_branch(self):
        files = [
            {"path": "assistant.ts", "content": "export function reply(message: string): string { return 'hello'; } document.querySelector('form')?.addEventListener('submit', () => {});"},
            {"path": "tests/assistant.test.ts", "content": "describe('reply', () => {});"},
        ]
        spec = {"title": "Friendly Plain Text Chat Assistant", "summary": "Unrelated TypeScript chat helper", "files": files}
        from agent_build import publish_build_as_pull_request
        with patch("agent_build._github_call") as github_call:
            with self.assertRaisesRegex(ValueError, "requires a production TypeScript module"):
                publish_build_as_pull_request(
                    "octocat/demo", "main", spec, "test-token",
                    task_context=(
                        "Build a complete TypeScript Task Manager web application with create/edit/delete tasks, "
                        "completion state, status filters, search, localStorage persistence, a user interface, "
                        "responsive styling and automated tests."
                    ),
                )
            github_call.assert_not_called()

    def test_task_manager_gate_rejects_generic_repository_crud_only(self):
        files = [{
            "path": "src/repository.ts",
            "content": """
                export interface Repository { get(id: string): unknown; list(): unknown[]; create(data: unknown): unknown; update(id: string, data: unknown): unknown; delete(id: string): void; }
                export class InMemoryRepository implements Repository { get(id: string) { return null; } list() { return []; } create(data: unknown) { return data; } update(id: string, data: unknown) { return data; } delete(id: string) {} }
                document.querySelector('form')?.addEventListener('submit', () => {});
            """,
        }, {
            "path": "index.html",
            "content": "<html><head><link rel='stylesheet' href='style.css'></head><body><main><form><input><button>Add</button></form><script src='app.js'></script></main></body></html>",
        }, {
            "path": "style.css",
            "content": "@media (max-width: 600px) { main { display: grid; } }",
        }]
        task = ("Build a complete TypeScript Task Manager web app with create/edit/delete tasks, "
                "complete/pending status, filters, search, localStorage, responsive UI and automated tests.")
        with self.assertRaisesRegex(ValueError, "Task Manager production code is missing"):
            from agent_build import validate_task_implementation_coverage
            validate_task_implementation_coverage("Task Manager", "", files, task)

    def test_task_manager_gate_accepts_feature_complete_source_and_tests(self):
        files = [
            {"path": "src/app.ts", "content": """
                interface Task { id: string; title: string; completed: boolean }
                const tasks: Task[] = [];
                function addTask(title: string) { tasks.push({id: crypto.randomUUID(), title, completed:false}); localStorage.setItem('tasks', JSON.stringify(tasks)); }
                function editTask(id: string, title: string) { const task = tasks.find(t => t.id === id); if (task) task.title = title; }
                function deleteTask(id: string) { const index = tasks.findIndex(t => t.id === id); if (index >= 0) tasks.splice(index, 1); }
                function filterTasks(status: string) { return tasks.filter(t => status === 'all' || (status === 'completed' ? t.completed : !t.completed)); }
                function searchTasks(query: string) { return tasks.filter(t => t.title.toLowerCase().includes(query.toLowerCase())); }
                function completeTask(id: string) { const task = tasks.find(t => t.id === id); if (task) task.completed = true; }
                document.querySelector('main')?.insertAdjacentHTML('beforeend', '<form><input><button>Add</button></form>');
                document.querySelector('form')?.addEventListener('submit', (event) => event.preventDefault());
            """},
            {"path": "index.html", "content": "<!doctype html><html><head><link rel='stylesheet' href='src/style.css'></head><body><main><form><input><button>Add</button></form><script type='module' src='dist/app.js'></script></main></body></html>"},
            {"path": "src/style.css", "content": "@media (max-width: 600px) { main { display: grid; grid-template-columns: 1fr; } }"},
            {"path": "tests/app.test.ts", "content": "describe('tasks', () => { it('creates a task', () => {}); });"},
        ]
        task = ("Build a complete TypeScript Task Manager web app with create/edit/delete tasks, "
                "complete/pending status, filters, search, localStorage, responsive UI and automated tests.")
        from agent_build import validate_task_implementation_coverage
        result = validate_task_implementation_coverage("Task Manager", "", files, task)
        self.assertTrue(result["passed"])


    def test_generated_documentation_claim_cannot_override_original_application_task(self):
        from agent_build import validate_task_implementation_coverage
        files = [{
            "path": "docs/NO_CHANGES.md",
            "content": "# No Changes Required. No code changes are required; only this documentation file was added."
        }]
        task = (
            "Build a complete TypeScript Task Manager web application with task CRUD, "
            "completion, filters, search, persistence, responsive UI and tests. "
            "A README may be included as an additional deliverable."
        )
        with self.assertRaisesRegex(ValueError, "no-change claim or placeholder content"):
            validate_task_implementation_coverage(
                "No code changes required",
                "A minimal documentation file was added; no features need implementation.",
                files,
                task_context=task,
            )

    def test_documentation_only_is_allowed_when_original_user_task_is_documentation(self):
        from agent_build import validate_task_implementation_coverage
        files = [{"path": "README.md", "content": "Updated installation instructions."}]
        result = validate_task_implementation_coverage(
            "Update README documentation",
            "Clarify setup instructions.",
            files,
            task_context="Update the README installation instructions and fix the setup guide.",
        )
        self.assertTrue(result["passed"])


    @patch("agent_build.time.sleep")
    @patch("agent_build._github_call")
    def test_execution_runner_polls_exact_run_until_success(self, github_call, sleep):
        run = {
            "id": 9876,
            "display_title": "Vector execution octocat/demo@vector-agent/candidate-test",
            "actor": {"login": "octocat"},
            "created_at": "2099-01-01T00:00:00Z",
            "html_url": "https://github.com/octocat/Vector-AI-/actions/runs/9876",
        }
        github_call.side_effect = [
            {"private": False},
            {"login": "octocat"},
            {},
            {"workflow_runs": [run]},
            {"id": 9876, "status": "in_progress", "conclusion": None},
            {"id": 9876, "status": "completed", "conclusion": "success"},
        ]
        result = run_isolated_project_checks("octocat/demo", "vector-agent/candidate-test", "token", timeout_seconds=30)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["run_id"], 9876)
        self.assertEqual(github_call.call_count, 6)

    @patch("agent_build.time.sleep")
    @patch("agent_build._github_call")
    def test_execution_runner_reports_terminal_failure(self, github_call, sleep):
        run = {
            "id": 9877,
            "display_title": "Vector execution octocat/demo@candidate",
            "actor": {"login": "octocat"},
            "created_at": "2099-01-01T00:00:00Z",
            "html_url": "https://github.com/octocat/Vector-AI-/actions/runs/9877",
        }
        github_call.side_effect = [
            {"private": False},
            {"login": "octocat"},
            {},
            {"workflow_runs": [run]},
            {"id": 9877, "status": "completed", "conclusion": "failure"},
        ]
        result = run_isolated_project_checks("octocat/demo", "candidate", "token", timeout_seconds=30)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["conclusion"], "failure")


if __name__ == "__main__":
    unittest.main()


class PhasedGenerationTests(unittest.TestCase):
    def test_truncated_file_retries_only_that_file_and_keeps_completed_files(self):
        from agent_build import generate_build_spec_in_phases
        calls = []

        def fake_generate(prompt, max_tokens, include_tools):
            calls.append(prompt)
            if "Return ONLY JSON:" in prompt:
                return '{"title":"Demo","summary":"Demo app","files":[' \
                       '{"path":"src/one.py","purpose":"first file"},' \
                       '{"path":"src/two.py","purpose":"second file"}]}'
            if "PATH: src/one.py" in prompt:
                return "print('one')\n<<<VECTOR_FILE_COMPLETE>>>"
            if "PATH: src/two.py" in prompt and "RETRY ONLY THIS FILE" not in prompt:
                return "print('truncated')"
            if "PATH: src/two.py" in prompt:
                assert "src/one.py" in prompt
                return "print('two')\n<<<VECTOR_FILE_COMPLETE>>>"
            raise AssertionError("Unexpected generation prompt")

        spec = generate_build_spec_in_phases(
            fake_generate, "base prompt", "Create a tiny Python app", "owner/repo", "existing source"
        )
        self.assertEqual([f["path"] for f in spec["files"]], ["src/one.py", "src/two.py"])
        self.assertIn("print('one')", spec["files"][0]["content"])
        self.assertIn("print('two')", spec["files"][1]["content"])
        self.assertEqual(sum("PATH: src/one.py" in p for p in calls), 1)
        self.assertEqual(sum("PATH: src/two.py" in p for p in calls), 2)

    def test_invalid_planner_json_stops_without_creating_a_build(self):
        from agent_build import generate_build_spec_in_phases

        def fake_generate(prompt, max_tokens, include_tools):
            return '{"title":"broken","files":['

        with self.assertRaisesRegex(ValueError, "planner returned incomplete or invalid JSON"):
            generate_build_spec_in_phases(
                fake_generate, "base", "Create a Python app", "owner/repo", ""
            )

