# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-26815: the run-dod-verify input decides the dod-verify job and nothing else."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "receipt-gate.yml"
)
INPUT = "run-dod-verify"


def _workflow() -> dict[Any, Any]:
    data = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _inputs() -> dict[str, Any]:
    # PyYAML reads the bare `on:` key as the boolean True.
    workflow = _workflow()
    return workflow.get("on", workflow.get(True))["workflow_call"]["inputs"]


def test_input_is_an_optional_boolean_that_defaults_to_true() -> None:
    spec = _inputs()[INPUT]
    assert spec["type"] == "boolean"
    assert spec["required"] is False
    assert spec["default"] is True


def test_dod_verify_runs_exactly_when_the_input_is_true() -> None:
    assert _workflow()["jobs"]["dod-verify"]["if"] == f"${{{{ inputs.{INPUT} }}}}"


def test_verify_does_not_depend_on_the_input() -> None:
    job = _workflow()["jobs"]["verify"]
    assert "if" not in job
    assert "needs" not in job
    assert INPUT not in yaml.safe_dump(job)
