# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""MCP client response model."""

from __future__ import annotations

from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from omnibase_core.enums.enum_mcp_client_operation import EnumMCPClientOperation
from omnibase_core.enums.enum_mcp_client_outcome import EnumMCPClientOutcome
from omnibase_core.enums.enum_mcp_client_refusal import EnumMCPClientRefusal


class ModelMCPClientResponse(BaseModel):
    """Result of an MCP client call.

    Attributes:
        operation: Operation the response answers.
        outcome: ok, refused, error or timeout.
        invocation_state: What is known of the remote invocation; required
            for a call_tool response whose outcome is not ok.
        refusal: Required when outcome is refused, and only then.
        content: Result payload as JSON text.
        correlation_id: Correlation ID from the request.
    """

    operation: EnumMCPClientOperation = Field(..., description="Answered operation")
    outcome: EnumMCPClientOutcome = Field(..., description="Call outcome")
    invocation_state: str | None = Field(
        default=None, min_length=1, description="State of the remote invocation"
    )
    refusal: EnumMCPClientRefusal | None = Field(
        default=None, description="Egress refusal reason"
    )
    content: str | None = Field(default=None, description="Result payload as JSON text")
    correlation_id: UUID | None = Field(default=None, description="Tracing ID")

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    @model_validator(mode="after")
    def _check_outcome_shape(self) -> Self:
        refused = self.outcome is EnumMCPClientOutcome.REFUSED
        if refused and self.refusal is None:
            raise ValueError("a refused response requires refusal")
        if not refused and self.refusal is not None:
            raise ValueError("refusal is only valid when outcome is refused")
        if (
            self.operation is EnumMCPClientOperation.CALL_TOOL
            and self.outcome is not EnumMCPClientOutcome.OK
            and self.invocation_state is None
        ):
            raise ValueError("a non-ok call_tool response requires invocation_state")
        return self


__all__ = ["ModelMCPClientResponse"]
