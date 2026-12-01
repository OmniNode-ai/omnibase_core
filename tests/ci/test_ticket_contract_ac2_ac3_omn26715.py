# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26715: AC2 and AC3 are declared and each is paired with a local-only proof.

The image build (AC2) and the stability-lane run (AC3) happen outside this
repository, so a hosted readback binds both criteria and a ``local_done_gate``
item per criterion carries the live proof.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "OMN-26715.yaml"


def _load() -> dict[str, Any]:
    loaded = yaml.safe_load(CONTRACT.read_text())
    assert isinstance(loaded, dict)
    return loaded


def test_ac2_and_ac3_are_declared() -> None:
    declared = {ac["id"] for req in _load()["requirements"] for ac in req["acceptance"]}
    assert {"AC1", "AC2", "AC3"} <= declared


def test_ac2_and_ac3_are_bound_by_a_hosted_readback() -> None:
    bound = {
        ac
        for item in _load()["dod_evidence"]
        if item.get("execution_scope") == "hosted_and_local"
        for ac in item.get("binds_ac", [])
    }
    assert {"AC2", "AC3"} <= bound


def test_ac2_and_ac3_each_have_a_local_done_gate_proof() -> None:
    local_ids = {
        item["id"]
        for item in _load()["dod_evidence"]
        if item.get("execution_scope") == "local_done_gate"
    }
    assert "dod-omn26715-ac2-image-health-local" in local_ids
    assert "dod-omn26715-ac3-stability-digest-local" in local_ids


def test_dod_verify_producer_fires_for_the_integration_base() -> None:
    """The gate that reads AC2/AC3 evidence must fire on an integration-branch base.

    The producer filtered ``pull_request`` to ``dev``/``main`` before this
    change, so a pull request into an integration branch never got the
    readback; this assertion fails at the merge base.
    """
    workflow = (
        Path(__file__).resolve().parents[2]
        / ".github"
        / "workflows"
        / "call-repo-evidence-gate.yml"
    )
    data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    # PyYAML 1.1 resolves the bare `on:` key to the boolean True.
    triggers = data.get("on", data.get(True))
    assert isinstance(triggers, dict)
    pull_request = triggers["pull_request"]
    assert "branches" not in (pull_request or {})
    assert "branches-ignore" not in (pull_request or {})
