from pathlib import Path


def test_isolated_checkout_does_not_override_checkout_token_with_empty_value():
    workflow = Path(".github/workflows/vector-execution.yml").read_text(encoding="utf-8")
    checkout_block = workflow.split("      - name: Check out target project without persisted credentials", 1)[1]
    checkout_block = checkout_block.split("      - name: Set up Python", 1)[0]

    assert "uses: actions/checkout@v4" in checkout_block
    assert 'token: ""' not in checkout_block
    assert "persist-credentials: false" in checkout_block
    assert "repository: ${{ inputs.repository }}" in checkout_block
    assert "ref: ${{ inputs.ref }}" in checkout_block


def test_isolated_checks_recognize_static_web_projects_without_package_json():
    workflow = Path(".github/workflows/vector-execution.yml").read_text(encoding="utf-8")
    assert "html_files =" in workflow
    assert "css_files =" in workflow
    assert "Static web project detected (HTML/CSS/JavaScript)." in workflow
    assert "Inline JavaScript syntax" in workflow
    assert "No supported Python, Node.js, or static HTML/CSS/JavaScript project was detected." in workflow


def test_isolated_checks_typecheck_typescript_and_require_a_real_test_runner():
    workflow = Path(".github/workflows/vector-execution.yml").read_text(encoding="utf-8")
    assert 'ts_files = [p for p in files if p.suffix.lower() in {".ts", ".tsx"}' in workflow
    assert 'TypeScript project type-check' in workflow
    assert 'TypeScript source type-check' in workflow
    assert '"--moduleResolution", "bundler"' in workflow
    assert 'TypeScript test files detected but no package.json/test runner is configured; tests skipped (not reported as passed).' in workflow
    assert 'TypeScript test files detected but package.json has no test script; tests skipped (not reported as passed).' in workflow
    assert 'TypeScript project test suite' in workflow
