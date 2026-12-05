# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Core-side wiring of the dependency-pin check (OMN-22360, AC7 and AC8).

The check runs in this repository's own CI through the same reusable workflow a
consumer calls, the workflow runs the validator module, and the policy holds no
baseline or allowlist. The canary refusal (an upward pin exits 1) is
test_runtime_passes_and_fails_with_file_overlays in test_runtime_dependency_pins.py.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
POLICY = (
    REPO_ROOT / "src" / "omnibase_core" / "contracts" / "dependency_pin_policy.yaml"
)


def test_own_ci_calls_the_reusable_dependency_pins_workflow() -> None:
    ci = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    job = ci["jobs"]["dependency-pins"]
    assert job["uses"] == "./.github/workflows/dependency-pins.yml"


def test_reusable_workflow_runs_the_validator_module() -> None:
    text = (WORKFLOWS / "dependency-pins.yml").read_text(encoding="utf-8")
    assert (
        "omnibase_core.nodes.node_dependency_pins_check_effect"
        ".runtime_dependency_pins_check" in text
    )


def test_policy_records_no_baseline_or_allowlist() -> None:
    policy = yaml.safe_load(POLICY.read_text(encoding="utf-8"))
    forbidden = [k for k in policy if "baseline" in k or "allowlist" in k]
    assert forbidden == []


def test_scheduled_due_check_reaches_the_validator_package() -> None:
    """The scheduled dispatch asks the same validator package whether a consumer is due."""
    text = (WORKFLOWS / "downstream-pin-due.yml").read_text(encoding="utf-8")
    assert (
        "omnibase_core.nodes.node_dependency_pins_check_effect"
        ".runtime_dependency_pin_due" in text
    )
    assert "publish-downstream-pin-bump.yml" in text


def test_policy_declares_the_due_margin_as_data_without_a_baseline() -> None:
    """The due margin is a policy value, and no baseline key stands beside it."""
    policy = yaml.safe_load(POLICY.read_text(encoding="utf-8"))
    assert isinstance(policy["due_margin_releases"], int)
    assert policy["due_margin_releases"] >= 1
    assert [k for k in policy if "baseline" in k or "allowlist" in k] == []
