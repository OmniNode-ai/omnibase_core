# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-26715: L4 producers must fire on pull requests into integration branches.

``CI Summary`` asserts ``repo-evidence / dod-verify`` and
``DB ownership CI twin (B1)`` on every pull_request run (L4). A pull request
whose base is ``integration/**`` never started either producer, so the summary
polled to its 130 minute deadline and failed closed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
PRODUCERS = ("call-repo-evidence-gate.yml", "check-db-ownership.yml")


@pytest.mark.unit
@pytest.mark.parametrize("name", PRODUCERS)
def test_producer_triggers_on_integration_base(name: str) -> None:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    triggers = data.get("on", data.get(True))
    branches = triggers["pull_request"]["branches"]
    assert "integration/**" in branches
    assert "dev" in branches
    assert "main" in branches


@pytest.mark.unit
def test_known_bad_base_filter_is_detected() -> None:
    bad = yaml.safe_load("on:\n  pull_request:\n    branches: [dev, main]\n")
    triggers = bad.get("on", bad.get(True))
    assert "integration/**" not in triggers["pull_request"]["branches"]
