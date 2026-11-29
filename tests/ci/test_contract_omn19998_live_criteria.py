# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-19998: the contract declares only the criteria the ticket carries (AC1 to AC3).

The ticket carries three acceptance criteria. A contract whose requirements still
declare a label the ticket dropped is read as CRITERIA_DRIFT by the landing
controller, even when every binding on that label is retired, because the
requirements block is editable and so its declaration is removed, not retired.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "OMN-19998.yaml"
TICKET_CRITERIA = {"AC1", "AC2", "AC3"}


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    loaded = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.mark.unit
def test_declared_criteria_are_the_ticket_criteria(contract: dict[str, Any]) -> None:
    declared = {
        ac["id"] for req in contract["requirements"] for ac in req["acceptance"]
    }
    assert declared == TICKET_CRITERIA


@pytest.mark.unit
def test_retired_bindings_name_existing_items(contract: dict[str, Any]) -> None:
    items = contract["dod_evidence"]
    ids = {item["id"] for item in items}
    for item in items:
        for retired in item.get("supersedes_ac_binding", []):
            assert retired["item"] in ids
