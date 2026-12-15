# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The scheduled dispatch of the downstream pin bump (OMN-22360)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SCHEDULE = ROOT / ".github" / "workflows" / "schedule-downstream-pin-bump.yml"
DUE = ROOT / ".github" / "workflows" / "downstream-pin-due.yml"
PUBLISH = ROOT / ".github" / "workflows" / "publish-downstream-pin-bump.yml"
MANIFEST = ROOT / "docs" / "downstream-repos.yaml"

pytestmark = pytest.mark.unit


def _steps() -> dict[str, dict[str, str]]:
    workflow = yaml.safe_load(DUE.read_text("utf-8"))
    return {s["name"]: s for s in workflow["jobs"]["decide"]["steps"]}


def test_schedule_is_cron_and_manual_only() -> None:
    triggers = yaml.safe_load(SCHEDULE.read_text("utf-8"))[True]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["schedule"][0]["cron"]


def test_scheduled_workflow_defines_no_inline_job() -> None:
    jobs = yaml.safe_load(SCHEDULE.read_text("utf-8"))["jobs"]
    assert [j["uses"] for j in jobs.values()] == [
        "./.github/workflows/downstream-pin-due.yml"
    ]
    assert "workflow_call" in yaml.safe_load(DUE.read_text("utf-8"))[True]


def test_dispatch_goes_through_the_existing_gate_with_override_tag() -> None:
    publish = yaml.safe_load(PUBLISH.read_text("utf-8"))
    assert set(publish[True]) == {"workflow_dispatch"}
    dispatch = _steps()["Dispatch publish-downstream-pin-bump.yml"]
    assert "gh workflow run publish-downstream-pin-bump.yml" in dispatch["run"]
    assert '-f override_tag="$TAG"' in dispatch["run"]
    assert "steps.due.outputs.due != ''" in dispatch["if"]
    assert "steps.chain.outputs.stale != ''" in dispatch["if"]
    assert "pr merge" not in DUE.read_text("utf-8")


def test_due_comes_from_the_validator_not_a_literal() -> None:
    ask = _steps()["Ask the validator whether any consumer is due"]
    assert "runtime_dependency_pin_due" in ask["run"]
    assert "due=true" in ask["run"]


def test_omnibase_infra_is_opted_in_with_its_companion_workflows() -> None:
    manifest = yaml.safe_load(MANIFEST.read_text("utf-8"))
    infra = next(r for r in manifest["repos"] if r["name"] == "omnibase_infra")
    assert infra["dependency_pin"]["companions"] == [
        ".github/workflows/ci.yml",
        ".github/workflows/imperative-contract-guard.yml",
    ]
    opted = [r["name"] for r in manifest["repos"] if "dependency_pin" in r]
    assert opted == ["omnibase_infra", "omnimemory"]
    memory = next(r for r in manifest["repos"] if r["name"] == "omnimemory")
    assert memory["dependency_pin"]["companions"] == [
        ".github/workflows/ci.yml",
        ".github/workflows/call-repo-evidence-gate.yml",
    ]


def test_chain_plan_runs_the_dispatch_runtime_and_the_train_by_workflow_dispatch() -> (
    None
):
    steps = _steps()
    plan = steps["Plan the core dev-tag chain"]["run"]
    assert "runtime_dependency_pin_dispatch" in plan
    train = steps["Dispatch the omnimarket sibling pin train"]
    assert "gh workflow run" in train["run"]
    assert "steps.chain.outputs.train != ''" in train["if"]
