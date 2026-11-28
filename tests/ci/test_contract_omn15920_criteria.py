# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-15920: every binding on a criterion the ticket no longer carries is retired.

The live ticket carries no AC1 or AC2 line, so the two items that bound them
would be a CRITERIA_DRIFT hold. The contract retires each binding with a typed
``supersedes_ac_binding`` entry on a later item; the items themselves stay.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "OMN-15920.yaml"
RETIRED = {
    ("dod-omn15920-pr1-two-entry-fixture-validates", "AC1"),
    ("dod-omn15920-pr2-announcement-carries-mcp", "AC2"),
}


@pytest.fixture(scope="module")
def items() -> list[dict[str, Any]]:
    loaded = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return list(loaded["dod_evidence"])


@pytest.mark.unit
def test_every_unticketed_binding_is_retired_with_a_typed_reason(
    items: list[dict[str, Any]],
) -> None:
    retired = {
        (r["item"], r["label"]): r
        for item in items
        for r in item.get("supersedes_ac_binding", [])
    }
    assert set(retired) == RETIRED
    for entry in retired.values():
        assert entry["reason_kind"] == "no_longer_applicable"
        assert entry["retired_by"]
        assert entry["retired_at"]


@pytest.mark.unit
def test_retired_items_still_exist_and_bind_their_label(
    items: list[dict[str, Any]],
) -> None:
    by_id = {item["id"]: item for item in items}
    for item_id, label in RETIRED:
        assert label in by_id[item_id]["binds_ac"]
