# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Test all runtime contracts have status: active [OMN-6353]."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

RUNTIME_CONTRACTS_DIR = Path(__file__).parent.parent.parent.parent / "contracts/runtime"


@pytest.mark.unit
@pytest.mark.parametrize(
    "contract_name",
    [
        "contract_loader_effect.yaml",
        "contract_registry_reducer.yaml",
        "event_bus_wiring_effect.yaml",
        "node_graph_reducer.yaml",
        "runtime_orchestrator.yaml",
    ],
)
def test_runtime_contract_has_active_status(contract_name: str) -> None:
    """Runtime contracts must have metadata.status = active."""
    with open(RUNTIME_CONTRACTS_DIR / contract_name) as f:
        contract = yaml.safe_load(f)
    metadata = contract.get("metadata", {})
    assert metadata.get("status") == "active", (
        f"{contract_name} must have metadata.status: active"
    )


@pytest.mark.unit
def test_no_planned_handler_status() -> None:
    """No handler_status: planned should remain in runtime contracts."""
    with open(RUNTIME_CONTRACTS_DIR / "event_bus_wiring_effect.yaml") as f:
        content = f.read()
    assert "handler_status: planned" not in content
