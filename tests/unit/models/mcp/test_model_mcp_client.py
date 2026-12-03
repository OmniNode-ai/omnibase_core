# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Tests for MCP client request, response and target models (OMN-26816)."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from omnibase_core.enums.enum_mcp_client_operation import EnumMCPClientOperation
from omnibase_core.enums.enum_mcp_client_outcome import EnumMCPClientOutcome
from omnibase_core.enums.enum_mcp_client_refusal import EnumMCPClientRefusal
from omnibase_core.enums.enum_mcp_client_transport_kind import (
    EnumMCPClientTransportKind,
)
from omnibase_core.models.mcp.model_mcp_client_request import ModelMCPClientRequest
from omnibase_core.models.mcp.model_mcp_client_response import ModelMCPClientResponse
from omnibase_core.models.mcp.model_mcp_client_target import ModelMCPClientTarget

MARKER = "marker-secret-7f3a9c"
CUTOFF = datetime(2030, 1, 1, tzinfo=UTC)


def _target(**kw: object) -> ModelMCPClientTarget:
    base: dict[str, object] = {
        "name": "partner",
        "transport_kind": EnumMCPClientTransportKind.STREAMABLE_HTTP,
        "endpoint": "https://example.invalid/mcp",
        "max_response_bytes": 1024,
    }
    base.update(kw)
    return ModelMCPClientTarget.model_validate(base)


def _req(**kw: object) -> ModelMCPClientRequest:
    base: dict[str, object] = {
        "operation": EnumMCPClientOperation.CALL_TOOL,
        "target": _target(),
        "tool_name": "t",
        "send_cutoff": CUTOFF,
    }
    base.update(kw)
    return ModelMCPClientRequest.model_validate(base)


def test_transport_kinds() -> None:
    assert {k.value for k in EnumMCPClientTransportKind} == {
        "streamable_http",
        "sse",
        "stdio",
    }


def test_refusals_are_four() -> None:
    assert len(EnumMCPClientRefusal) == 4


# AC1
def test_call_tool_valid() -> None:
    assert _req().tool_name == "t"


def test_call_tool_without_tool_name_refused() -> None:
    with pytest.raises(ValidationError):
        _req(tool_name=None)
    with pytest.raises(ValidationError):
        _req(tool_name="")


@pytest.mark.parametrize(
    "op", [EnumMCPClientOperation.INITIALIZE, EnumMCPClientOperation.LIST_TOOLS]
)
def test_non_call_with_arguments_refused(op: EnumMCPClientOperation) -> None:
    assert _req(operation=op, tool_name=None, send_cutoff=None).arguments == {}
    with pytest.raises(ValidationError):
        _req(operation=op, tool_name=None, send_cutoff=None, arguments={"a": 1})
    with pytest.raises(ValidationError):
        _req(operation=op, send_cutoff=None)


# AC2
def test_call_tool_non_ok_without_state_refused() -> None:
    for outcome in (EnumMCPClientOutcome.ERROR, EnumMCPClientOutcome.TIMEOUT):
        with pytest.raises(ValidationError):
            ModelMCPClientResponse(
                operation=EnumMCPClientOperation.CALL_TOOL, outcome=outcome
            )
        ok = ModelMCPClientResponse(
            operation=EnumMCPClientOperation.CALL_TOOL,
            outcome=outcome,
            invocation_state="sent",
        )
        assert ok.invocation_state == "sent"


@pytest.mark.parametrize(
    "op", [EnumMCPClientOperation.INITIALIZE, EnumMCPClientOperation.LIST_TOOLS]
)
def test_other_ops_non_ok_without_state_valid(op: EnumMCPClientOperation) -> None:
    r = ModelMCPClientResponse(operation=op, outcome=EnumMCPClientOutcome.ERROR)
    assert r.invocation_state is None


def test_refused_without_refusal_refused() -> None:
    with pytest.raises(ValidationError):
        ModelMCPClientResponse(
            operation=EnumMCPClientOperation.LIST_TOOLS,
            outcome=EnumMCPClientOutcome.REFUSED,
        )
    r = ModelMCPClientResponse(
        operation=EnumMCPClientOperation.LIST_TOOLS,
        outcome=EnumMCPClientOutcome.REFUSED,
        refusal=EnumMCPClientRefusal.TARGET_NOT_ALLOWED,
    )
    assert r.refusal is EnumMCPClientRefusal.TARGET_NOT_ALLOWED


def test_refusal_with_ok_outcome_refused() -> None:
    with pytest.raises(ValidationError):
        ModelMCPClientResponse(
            operation=EnumMCPClientOperation.LIST_TOOLS,
            outcome=EnumMCPClientOutcome.OK,
            refusal=EnumMCPClientRefusal.TARGET_NOT_ALLOWED,
        )


# AC3
def test_call_tool_requires_send_cutoff() -> None:
    with pytest.raises(ValidationError):
        _req(send_cutoff=None)


def test_send_cutoff_must_be_timezone_aware() -> None:
    with pytest.raises(ValidationError):
        _req(send_cutoff=datetime(2030, 1, 1))


def test_target_max_response_bytes_required_and_positive() -> None:
    with pytest.raises(ValidationError):
        ModelMCPClientTarget.model_validate(
            {
                "name": "p",
                "transport_kind": EnumMCPClientTransportKind.SSE,
                "endpoint": "https://example.invalid",
            }
        )
    for bad in (0, -1):
        with pytest.raises(ValidationError):
            _target(max_response_bytes=bad)


# AC4
def test_auth_value_never_dumped() -> None:
    t = _target(auth_value=MARKER)
    assert MARKER not in t.model_dump_json()
    assert MARKER not in repr(t)
    assert MARKER not in str(t.model_dump())
    assert t.auth_value is not None
    assert t.auth_value.get_secret_value() == MARKER
    assert MARKER not in _req(target=t).model_dump_json()
