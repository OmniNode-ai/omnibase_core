# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26783: the ticket contract carries every criterion the live ticket carries.

AC2 and AC3 are settled in omnibase_infra and omnimarket, so each is declared
under requirements bound by a hosted readback item, and paired with
``local_done_gate`` items that run the sibling regression tests.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "OMN-26783.yaml"
SIBLING_ACS = {"AC2", "AC3"}


def _load() -> dict[str, Any]:
    loaded = yaml.safe_load(CONTRACT.read_text())
    assert isinstance(loaded, dict)
    return loaded


def test_ac2_and_ac3_are_declared() -> None:
    declared = {ac["id"] for req in _load()["requirements"] for ac in req["acceptance"]}
    assert declared >= SIBLING_ACS


def test_ac2_and_ac3_are_bound_by_hosted_readback_and_local_pairs() -> None:
    items = _load()["dod_evidence"]
    bound = {
        ac
        for item in items
        if item.get("execution_scope") == "hosted_and_local"
        for ac in item.get("binds_ac", [])
    }
    assert bound >= SIBLING_ACS
    local = [i for i in items if i.get("execution_scope") == "local_done_gate"]
    assert len(local) >= len(SIBLING_ACS)


def test_declared_ac2_and_ac3_accept_a_prefixed_pin_through_the_core_reader() -> None:
    """Pin each sibling criterion with ``sha256:<hex>``; core must read the bare digest."""
    from omnibase_core.models.ticket.model_ac_binding import ModelAcBinding
    from omnibase_core.nodes.node_done_write_receipt_gate_compute.handler_done_write_receipt_gate import (
        criterion_pin_hash,
    )

    for req in _load()["requirements"]:
        for ac in req["acceptance"]:
            if ac["id"] not in SIBLING_ACS:
                continue
            bare = criterion_pin_hash(ac["statement"])
            binding = ModelAcBinding(label=ac["id"], criterion_hash=f"sha256:{bare}")
            assert binding.criterion_hash == bare
