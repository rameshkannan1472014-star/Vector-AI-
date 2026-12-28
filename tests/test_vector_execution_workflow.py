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
