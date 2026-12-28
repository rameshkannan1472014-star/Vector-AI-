from agent_build import extract_repository_from_prompt, is_chat_build_request, resolve_chat_build_prompt


def test_explicit_repository_and_task_routes_from_chat():
    prompt = (
        "Build a ProjectFlow task manager in repository "
        "rameshkannan1472014-star/short using Node.js and Express."
    )
    assert extract_repository_from_prompt(prompt) == "rameshkannan1472014-star/short"
    assert is_chat_build_request(prompt)


def test_repository_reply_reuses_previous_coding_task():
    history = [
        {
            "role": "user",
            "content": (
                "Build a complete ProjectFlow task manager with CRUD, search, "
                "filtering, pagination, SQLite persistence and automated tests."
            ),
        }
    ]
    follow_up = "Repository: rameshkannan1472014-star/short"
    resolved = resolve_chat_build_prompt(follow_up, history)
    assert "ProjectFlow task manager" in resolved
    assert "rameshkannan1472014-star/short" in resolved
    assert is_chat_build_request(resolved)


def test_unrelated_repository_message_does_not_invent_a_task():
    assert resolve_chat_build_prompt("Repository: owner/repo", []) == "Repository: owner/repo"
