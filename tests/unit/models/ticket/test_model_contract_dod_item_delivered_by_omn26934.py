# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26934: a product-repo ticket contract can bind a criterion as delivered_by.

The criteria-drift check refuses a slice of a multi-repository ticket unless every
live criterion is bound. ``delivered_by`` is the field the verifier reads (omnimarket
``node_dod_verify``) to count a criterion as bound by another change and to hold the
Done write until that change merges. Without it here a contract carrying the entry is
refused as an extra input. These tests pin the field, the shape the verifier's merge
reader depends on, and that a malformed or unknown entry is still refused.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from omnibase_core.models.ticket.model_contract_delivered_by import (
    ModelContractDeliveredBy,
)
from omnibase_core.models.ticket.model_contract_dod_item import ModelContractDodItem
from omnibase_core.models.ticket.model_ticket_contract import ModelTicketContract

pytestmark = pytest.mark.unit


def _item(item_id: str, binds_ac: list[str], **extra: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": item_id,
        "description": "the evidence for one criterion",
        "source": "manual",
        "checks": [
            {"check_type": "test_passes", "check_value": "uv run pytest tests -q"}
        ],
        "binds_ac": binds_ac,
    }
    item.update(extra)
    return item


def _contract(*items: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "ticket_id": "OMN-1",
        "title": "a slice of a multi-repository ticket",
        "dod_evidence": list(items),
    }


def test_ac1_a_ticket_contract_binding_criteria_as_delivered_by_validates() -> None:
    contract = ModelTicketContract.model_validate(
        _contract(
            _item("dod-omn-1-ac1", ["AC1"]),
            _item(
                "dod-omn-1-elsewhere",
                [],
                delivered_by=[
                    {"label": "AC2", "change": "OmniNode-ai/omnimarket#7371"},
                    {"label": "AC3", "change": "omnibase_infra#4001"},
                ],
            ),
        )
    )

    delivered = contract.dod_evidence[1].delivered_by
    assert [(d.label, d.change) for d in delivered] == [
        ("AC2", "OmniNode-ai/omnimarket#7371"),
        ("AC3", "omnibase_infra#4001"),
    ]


def test_ac2_the_entry_names_the_change_the_done_write_waits_on() -> None:
    entry = ModelContractDeliveredBy.model_validate(
        {"label": "ac2", "change": " omnimarket#7371 "}
    )
    assert entry.change == "omnimarket#7371"
    assert entry.label == "ac2"


@pytest.mark.parametrize(
    "bad",
    [
        {"label": "AC2"},
        {"change": "omnimarket#7371"},
        {"label": "AC2", "change": "omnimarket"},
        {"label": "AC2", "change": "omnimarket#0"},
        {"label": "AC2", "change": "a/b/c#1"},
        {"label": "criterion two", "change": "omnimarket#1"},
        {"label": "AC2", "change": "omnimarket#1", "merged": True},
    ],
)
def test_ac3_a_malformed_entry_is_refused_so_it_cannot_bind_a_criterion(
    bad: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        ModelContractDeliveredBy.model_validate(bad)


def test_ac3_an_item_carries_no_delivered_by_by_default_and_unknown_keys_still_refuse() -> (
    None
):
    item = ModelContractDodItem.model_validate(_item("dod-omn-1-ac1", ["AC1"]))
    assert item.delivered_by == ()
    with pytest.raises(ValidationError):
        ModelContractDodItem.model_validate(
            _item("dod-omn-1-ac1", ["AC1"], delivered_elsewhere=[])
        )
