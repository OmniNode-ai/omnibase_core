# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-28723: the shared evidence gate sets up Node when the caller asks for it."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[3] / ".github" / "workflows" / "receipt-gate.yml"
)
ASKED = "inputs.node-version != ''"


def _workflow() -> dict[Any, Any]:
    data = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _workflow()["jobs"]["dod-verify"]["steps"]
    return steps


def _step(step_id: str) -> dict[str, Any]:
    for step in _steps():
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"step with id {step_id!r} not found in dod-verify")


def test_node_version_input_is_optional_and_asks_for_nothing_by_default() -> None:
    workflow = _workflow()
    # PyYAML reads the bare `on:` key as the boolean True.
    trigger = workflow.get(True, workflow.get("on"))
    spec = trigger["workflow_call"]["inputs"]["node-version"]
    assert spec["type"] == "string"
    assert spec["required"] is False
    assert spec["default"] == ""


def test_node_setup_installs_the_requested_version_from_a_pinned_action() -> None:
    step = _step("setup_node")
    assert re.fullmatch(r"actions/setup-node@[0-9a-f]{40}", step["uses"])
    assert step["with"]["node-version"] == "${{ inputs.node-version }}"
    assert step["with"]["package-manager-cache"] is False


def test_node_setup_runs_only_when_asked_and_when_evidence_runs() -> None:
    terms = _step("setup_node")["if"].split(" && ")
    assert ASKED in terms
    assert set(_step("pg_env")["if"].split(" && ")) <= set(terms)


@pytest.mark.parametrize("check_step", ["head_verify", "base_control"])
def test_node_setup_precedes_the_steps_that_run_checks(check_step: str) -> None:
    ids = [step.get("id") for step in _steps()]
    assert ids.index("setup_node") < ids.index(check_step)


def test_a_failed_node_setup_is_counted_in_shadow_mode() -> None:
    assert _step("setup_node")["continue-on-error"] == "${{ inputs.shadow == 'true' }}"
    script = next(s for s in _steps() if s.get("name") == "Summarise")["run"]
    loop = re.search(r"for step_id in (.+); do", script)
    assert loop is not None
    order = loop.group(1).split()
    assert order.index("pg_env") < order.index("setup_node")
    assert order.index("setup_node") < order.index("head_verify")
