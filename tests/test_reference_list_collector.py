import importlib.util
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "collectors" / "reference_list_collector.py"
SPEC = importlib.util.spec_from_file_location("reference_list_collector", MODULE_PATH)
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)


def test_extracts_only_allowlisted_reference_url_shapes():
    text = """
    https://stackoverflow.com/questions/28877857/transactional-spring-mybatis-not-working
    https://stackoverflow.com/questions/78102526/postgressql-backfill-data-if-doesnt-exist-for-a-start-period
    https://github.com/pallets/flask/blob/main/docs/api.rst
    https://example.com/anything
    https://github.com/attacker/repo/blob/main/docs/api.rst
    """
    assert collector.extract_references(text) == [
        "https://stackoverflow.com/questions/28877857/transactional-spring-mybatis-not-working",
        "https://stackoverflow.com/questions/78102526/postgressql-backfill-data-if-doesnt-exist-for-a-start-period",
        "https://github.com/pallets/flask/blob/main/docs/api.rst",
    ]


def test_html_text_extractor_preserves_readable_blocks():
    parser = collector.PlainText()
    parser.feed("<p>Question</p><pre><code>print('ok')</code></pre>")
    result = parser.get_text()
    assert "Question" in result
    assert "print('ok')" in result


def test_payload_hash_is_deterministic_and_approved():
    payload = collector.make_payload(
        "github", "Flask docs", "https://github.com/pallets/flask/blob/main/docs/api.rst",
        "A sufficiently long documentation excerpt for this unit test.",
        "Python", "Flask", "API reference", "BSD-3-Clause",
    )
    assert payload["permission_status"] == "approved"
    assert payload["content_hash"] == collector.hashlib.sha256(
        payload["content"].encode("utf-8")
    ).hexdigest()


def test_short_content_is_rejected():
    try:
        collector.make_payload("github", "short", "https://example.com/doc", "tiny",
                               "Python", "Flask", "API", "BSD-3-Clause")
    except ValueError:
        return
    raise AssertionError("Short content must not be ingested.")
