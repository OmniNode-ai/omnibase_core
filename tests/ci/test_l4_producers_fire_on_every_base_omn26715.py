# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26715: asserted L4 producers must fire for a pull request on any base.

CI Summary asserts "DB ownership CI twin (B1)" and "repo-evidence / dod-verify"
on every pull_request event. A producer that filters ``pull_request`` to
``branches: [dev, main]`` never emits its context for a pull request into an
integration branch, so CI Summary waits out its poll deadline and fails closed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS_DIR = Path(__file__).resolve().parents[2] / ".github" / "workflows"

ASSERTED_PULL_REQUEST_PRODUCERS = (
    "check-db-ownership.yml",
    "call-repo-evidence-gate.yml",
)


@pytest.mark.parametrize("filename", ASSERTED_PULL_REQUEST_PRODUCERS)
def test_asserted_producer_has_no_base_branch_filter(filename: str) -> None:
    data = yaml.safe_load((WORKFLOWS_DIR / filename).read_text(encoding="utf-8"))
    # PyYAML 1.1 resolves the bare `on:` key to the boolean True.
    triggers = data.get("on", data.get(True))
    assert isinstance(triggers, dict)
    pull_request = triggers["pull_request"]
    assert "branches" not in pull_request, (
        f"{filename} filters pull_request to {pull_request.get('branches')}; "
        "an asserted L4 context must be produced for every base branch"
    )
    assert "branches-ignore" not in pull_request
