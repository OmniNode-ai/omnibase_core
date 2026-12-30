# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The relay_requires rule: a relayed message names one effect and one target (OMN-28116).

The rule data below is the shape the ledger writers declare; rows are what they send,
with every cell value held as a list.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from omnibase_core.nodes.node_relay_requires_check_compute.handler import (
    evaluate_relay_requires,
)

pytestmark = pytest.mark.unit

FIX = "FIX: give the MSG effect=<word> and to=<target>"
RULE: dict[str, object] = {
    "rule_id": "relay_requires",
    "row_type": "MSG",
    "trigger_cell": "verbatim",
    "effect_cell": "effect",
    "effects": ["withdraws", "amends", "informs", "answers"],
    "target_cell": "to",
    "forbidden_targets": ["", "all", "*", "none", "unknown", "tbd", "n/a", "-"],
    "target_pattern": "^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    "fix": FIX,
    "evaluator_module": "omnibase_core.nodes.node_relay_requires_check_compute.handler",
    "evaluator_function": "evaluate_relay_requires",
}


def _row(row_type: str = "MSG", **cells: list[str]) -> dict[str, object]:
    base = {"verbatim": ["encoded"], "effect": ["informs"], "to": ["lane-a"]}
    base.update(cells)
    return {"row_type": row_type, "cells": {k: v for k, v in base.items() if v}}


def _refusals(*rows: dict[str, object]) -> list[str]:
    return evaluate_relay_requires(rule=RULE, rows=list(rows))["refusals"]


@pytest.mark.parametrize("effect", ["withdraws", "amends", "informs", "answers"])
def test_each_declared_effect_with_one_target_is_admitted(effect: str) -> None:
    assert _refusals(_row(effect=[effect])) == []


@pytest.mark.parametrize(
    "effect", [[], [""], ["bad"], ["Informs"], ["informs", "amends"]]
)
def test_effect_must_be_one_declared_word(effect: list[str]) -> None:
    (refusal,) = _refusals(_row(effect=effect))
    assert refusal.startswith("relay_requires: effect= ")
    assert refusal.endswith(FIX)


@pytest.mark.parametrize(
    "target",
    [
        [],
        ["lane-a", "lane-b"],
        [""],
        ["all"],
        ["none"],
        ["unknown"],
        ["tbd"],
        ["n/a"],
        ["*"],
        ["-"],
        ["lane a"],
        ["lane-a,lane-b"],
        ["lane-a\n"],
    ],
)
def test_target_must_be_one_named_address(target: list[str]) -> None:
    (refusal,) = _refusals(_row(to=target))
    assert refusal.startswith("relay_requires: to= ")
    assert refusal.endswith(FIX)


def test_a_forbidden_word_is_refused_even_when_it_matches_the_pattern() -> None:
    rule = {**RULE, "target_pattern": ".*", "forbidden_targets": ["all"]}
    result = evaluate_relay_requires(rule=rule, rows=[_row(to=["all"])])
    assert len(result["refusals"]) == 1


def test_a_row_with_both_cells_wrong_names_both() -> None:
    refusals = _refusals(_row(effect=[], to=[]))
    assert [r.split(" ")[1] for r in refusals] == ["effect=", "to="]


def test_every_selected_row_is_judged() -> None:
    rows = (_row("STATUS"), _row(), _row(effect=["bad"]), _row(to=["all"]))
    assert len(_refusals(*rows)) == 2


def test_a_row_of_another_type_or_without_the_trigger_is_not_judged() -> None:
    assert _refusals(_row("STATUS", effect=[])) == []
    assert _refusals(_row(verbatim=[], effect=[])) == []


@pytest.mark.parametrize(
    "rule",
    [
        {**RULE, "target_pattern": "("},
        {k: v for k, v in RULE.items() if k != "effects"},
        {**RULE, "surprise": "x"},
    ],
)
def test_an_unusable_rule_raises_a_value_error(rule: dict[str, object]) -> None:
    # The caller turns ValueError into a refusal, so a broken rule admits nothing.
    with pytest.raises(ValidationError):
        evaluate_relay_requires(rule=rule, rows=[_row()])


def test_a_row_with_an_unknown_field_is_not_accepted() -> None:
    with pytest.raises(ValidationError):
        evaluate_relay_requires(rule=RULE, rows=[{**_row(), "surprise": "x"}])


def test_the_contract_binds_the_handler_that_answers() -> None:
    contract = yaml.safe_load(
        (
            Path(__file__).parents[4]
            / "src/omnibase_core/nodes/node_relay_requires_check_compute/contract.yaml"
        ).read_text(encoding="utf-8")
    )
    assert contract["handler_routing"]["default_handler"] == (
        "handler:NodeRelayRequiresCheckCompute"
    )
    assert "validator_node" in contract["tags"]
