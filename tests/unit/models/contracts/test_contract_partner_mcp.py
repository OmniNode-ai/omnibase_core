# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Fixture-backed acceptance tests for the ``partner_mcp`` block (OMN-26810)."""

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from omnibase_core.models.contracts.model_contract_base import ModelContractBase

pytestmark = pytest.mark.unit
FIXTURES = Path(__file__).parent / "fixtures" / "partner_mcp"
SCHEMA_PATH = (
    Path(__file__).parents[4] / "src/omnibase_core/schemas/node_contract.schema.json"
)
SRC = Path(__file__).parents[4] / "src/omnibase_core"


class PartnerContract(ModelContractBase):
    """Concrete reader: ModelContractBase is abstract and cannot be built."""

    def validate_node_specific_config(self) -> None:
        """No specialization requirements beyond the base contract."""


def _fixture() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((FIXTURES / "cognee.yaml").read_text())
    return data


def _row(data: dict[str, Any], name: str) -> dict[str, Any]:
    row: dict[str, Any] = next(
        r for r in data["partner_mcp"]["tools"] if r["exposed_name"] == name
    )
    return row


def test_cognee_block_with_four_tools_validates() -> None:
    contract = PartnerContract.model_validate(_fixture())
    assert contract.partner_mcp is not None
    assert [t.exposed_name for t in contract.partner_mcp.tools] == [
        "cognee_recall",
        "cognee_cognify_status",
        "cognee_remember",
        "cognee_forget",
    ]
    assert contract.mcp is not None and len(contract.mcp.tools) == 4


def _rule1(d: dict[str, Any]) -> None:
    d["partner_mcp"]["partner"]["id"] = "Cognee"


def _rule1_prefix(d: dict[str, Any]) -> None:
    _row(d, "cognee_recall")["exposed_name"] = "other_recall"
    d["mcp"]["tools"][0]["tool_name"] = "other_recall"


def _rule2_missing_row(d: dict[str, Any]) -> None:
    d["partner_mcp"]["tools"].pop()


def _rule2_no_mcp(d: dict[str, Any]) -> None:
    del d["mcp"]


def _rule2_expose_false(d: dict[str, Any]) -> None:
    d["mcp"]["expose"] = False


def _rule3(d: dict[str, Any]) -> None:
    d["mcp"]["tools"][0]["command_topic"] = "onex.cmd.omnimarket.cognee-other.v1"


def _rule4(d: dict[str, Any]) -> None:
    _row(d, "cognee_remember")["retry"]["max_attempts"] = 2


def _rule5a(d: dict[str, Any]) -> None:
    d["partner_mcp"]["auth"] = {
        "scheme": "header",
        "header_name": "Authorization",
        "credential_ref": "COGNEE_KEY",
    }


def _rule5(d: dict[str, Any]) -> None:
    d["partner_mcp"]["auth"]["credential_ref"] = "COGNEE_KEY"


def _rule6(d: dict[str, Any]) -> None:
    d["partner_mcp"]["auth"] = {
        "scheme": "bearer",
        "header_name": None,
        "credential_ref": "COGNEE_KEY",
    }
    d["partner_mcp"]["egress"]["destination"] = "external"


def _rule7(d: dict[str, Any]) -> None:
    d["partner_mcp"]["upstream"]["per_attempt_timeout_seconds"] = 11


def _dup_exposed(d: dict[str, Any]) -> None:
    d["partner_mcp"]["tools"].append(copy.deepcopy(_row(d, "cognee_recall")))


def _dup_tool(d: dict[str, Any]) -> None:
    d["mcp"]["tools"].append(copy.deepcopy(d["mcp"]["tools"][0]))


REFUSALS: list[tuple[str, Callable[[dict[str, Any]], None], str]] = [
    ("rule1_id", _rule1, "partner.id"),
    ("rule1_prefix", _rule1_prefix, "exposed_name"),
    ("rule2_set_mismatch", _rule2_missing_row, "exposed_name"),
    ("rule2_no_mcp", _rule2_no_mcp, "partner_mcp requires an mcp block"),
    ("rule2_expose_false", _rule2_expose_false, "expose"),
    ("rule3_topic", _rule3, "command_topic"),
    ("rule4_write_retry", _rule4, "max_attempts"),
    ("rule5a_header", _rule5a, "header_name"),
    ("rule5_none_with_ref", _rule5, "credential_ref"),
    ("rule6_external", _rule6, "egress_destination_unsupported"),
    ("rule7_budget", _rule7, "timeout budget"),
    ("dup_exposed_name", _dup_exposed, "duplicate tools.exposed_name"),
    ("dup_tool_name", _dup_tool, "duplicate tool_name"),
]


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [(m, n) for _, m, n in REFUSALS],
    ids=[i for i, _, _ in REFUSALS],
)
def test_bad_shape_is_refused_naming_the_field(
    mutate: Callable[[dict[str, Any]], None], needle: str
) -> None:
    data = _fixture()
    mutate(data)
    with pytest.raises(ValidationError, match=re.escape(needle)):
        PartnerContract.model_validate(data)


def test_rule1_pattern_is_reported_on_the_field() -> None:
    data = _fixture()
    _rule1(data)
    with pytest.raises(ValidationError) as exc_info:
        PartnerContract.model_validate(data)
    assert any(e["loc"][-1] == "id" for e in exc_info.value.errors())


def _with_timeout_and_backoff(timeout: int, backoff: float) -> dict[str, Any]:
    """cognee_recall budget: 2 * 10 + backoff + 5 + 2 seconds."""
    data = _fixture()
    _row(data, "cognee_recall")["retry"]["backoff_seconds"] = backoff
    data["mcp"]["tools"][0]["timeout_seconds"] = timeout
    return data


def test_budget_refuses_at_the_sum() -> None:
    with pytest.raises(ValidationError, match="timeout budget 28000 ms"):
        PartnerContract.model_validate(_with_timeout_and_backoff(28, 1.0))


def test_budget_admits_one_millisecond_above_the_sum() -> None:
    # backoff 0.999 makes the sum 27.999 s, one millisecond below timeout 28.
    PartnerContract.model_validate(_with_timeout_and_backoff(28, 0.999))


def test_budget_refuses_below_the_sum() -> None:
    with pytest.raises(ValidationError, match="timeout budget"):
        PartnerContract.model_validate(_with_timeout_and_backoff(20, 1.0))


@pytest.mark.parametrize("attempts", [0, 6])
def test_attempts_out_of_range_refused(attempts: int) -> None:
    data = _fixture()
    _row(data, "cognee_recall")["retry"]["max_attempts"] = attempts
    with pytest.raises(ValidationError, match="max_attempts"):
        PartnerContract.model_validate(data)


def test_negative_backoff_refused() -> None:
    data = _fixture()
    _row(data, "cognee_recall")["retry"]["backoff_seconds"] = -0.5
    with pytest.raises(ValidationError, match="backoff_seconds"):
        PartnerContract.model_validate(data)


def test_zero_timeout_refused() -> None:
    data = _fixture()
    data["partner_mcp"]["upstream"]["per_attempt_timeout_seconds"] = 0
    with pytest.raises(ValidationError, match="per_attempt_timeout_seconds"):
        PartnerContract.model_validate(data)


def test_unknown_key_in_block_refused() -> None:
    data = _fixture()
    data["partner_mcp"]["daily_call_ceiling"] = 10
    with pytest.raises(ValidationError, match="daily_call_ceiling"):
        PartnerContract.model_validate(data)


def test_contract_without_partner_mcp_validates_unchanged() -> None:
    data = _fixture()
    del data["partner_mcp"]
    contract = PartnerContract.model_validate(data)
    assert contract.partner_mcp is None


def test_exported_schema_matches_model() -> None:
    """The committed schema is generated from the owning model, never hand edited."""
    assert json.loads(SCHEMA_PATH.read_text()) == ModelContractBase.model_json_schema()
    assert "partner_mcp" in json.loads(SCHEMA_PATH.read_text())["properties"]


def test_core_imports_nothing_from_omnimarket() -> None:
    pattern = re.compile(r"^\s*(from|import)\s+omnimarket\b", re.MULTILINE)
    partner_modules = sorted(
        (SRC / "models/contracts").glob("model_contract_partner_mcp*.py")
    )
    assert partner_modules, "partner_mcp models must exist to be checked"
    offenders = [str(p) for p in SRC.rglob("*.py") if pattern.search(p.read_text())]
    assert offenders == []
