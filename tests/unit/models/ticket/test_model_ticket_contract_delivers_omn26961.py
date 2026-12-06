# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26961: a ticket contract declares which of its ticket's criteria it delivers.

The hand-off criteria-drift check reads a top-level ``delivers`` list. Without the
field here a contract carrying it fails validation as an extra input. These tests
pin that a contract with ``delivers`` validates and round-trips, that one without
is unchanged, and that a malformed, duplicate or unbound label is refused.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from omnibase_core.models.ticket.model_ticket_contract import ModelTicketContract

pytestmark = pytest.mark.unit


def _item(item_id: str, binds_ac: list[str]) -> dict[str, Any]:
    return {
        "id": item_id,
        "description": "the evidence for one criterion",
        "source": "manual",
        "checks": [
            {"check_type": "test_passes", "check_value": "uv run pytest tests -q"}
        ],
        "binds_ac": binds_ac,
    }


def _contract(**extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": "1.0.0",
        "ticket_id": "OMN-1",
        "title": "a slice of a multi-criterion ticket",
        "dod_evidence": [_item("dod-1", ["AC2"]), _item("dod-2", ["AC3"])],
    }
    data.update(extra)
    return data


def test_ac1_a_contract_with_delivers_validates_and_round_trips() -> None:
    contract = ModelTicketContract.model_validate(_contract(delivers=["AC2", "AC3"]))
    assert contract.delivers == ("AC2", "AC3")
    again = ModelTicketContract.from_yaml(contract.to_yaml())
    assert again.delivers == ("AC2", "AC3")
    assert yaml.safe_load(contract.to_yaml())["delivers"] == ["AC2", "AC3"]


def test_ac2_a_contract_without_delivers_is_unchanged() -> None:
    contract = ModelTicketContract.model_validate(_contract())
    assert contract.delivers == ()
    assert "delivers" not in contract.model_dump()
    assert "delivers" not in yaml.safe_load(contract.to_yaml())


@pytest.mark.parametrize("bad", ["criterion two", "AC", "2", "AC2!", ""])
def test_ac3_a_malformed_label_is_refused(bad: str) -> None:
    with pytest.raises(ValidationError):
        ModelTicketContract.model_validate(_contract(delivers=[bad]))


def test_ac3_a_duplicate_label_is_refused() -> None:
    with pytest.raises(ValidationError, match="duplicate"):
        ModelTicketContract.model_validate(_contract(delivers=["AC2", "ac-2"]))


def test_ac3_a_label_the_contract_does_not_bind_is_refused() -> None:
    with pytest.raises(ValidationError, match="AC4"):
        ModelTicketContract.model_validate(_contract(delivers=["AC2", "AC4"]))


def test_ac3_a_label_bound_as_delivered_by_counts_as_present() -> None:
    data = _contract(delivers=["AC1"])
    data["dod_evidence"][0]["delivered_by"] = [{"label": "AC1", "change": "repo#1"}]
    assert ModelTicketContract.model_validate(data).delivers == ("AC1",)


def test_own_contract_binds_every_live_criterion_of_the_ticket() -> None:
    """contracts/OMN-26961.yaml binds AC1 to AC3 so dod-verify has no unbound criterion."""
    from pathlib import Path

    path = Path(__file__).resolve().parents[4] / "contracts" / "OMN-26961.yaml"
    contract = ModelTicketContract.from_yaml(path.read_text())
    bound = {label for item in contract.dod_evidence for label in item.binds_ac}
    assert {"AC1", "AC2", "AC3"} <= bound
