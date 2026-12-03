# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""MCP client request model."""

from __future__ import annotations

from typing import Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from omnibase_core.enums.enum_mcp_client_operation import EnumMCPClientOperation
from omnibase_core.models.mcp.model_mcp_client_target import ModelMCPClientTarget


class ModelMCPClientRequest(BaseModel):
    """Outbound MCP client request.

    Attributes:
        operation: initialize, list_tools or call_tool.
        target: Where the call goes.
        tool_name: Required for call_tool.
        arguments: Tool arguments; call_tool only.
        send_cutoff: Absolute timezone-aware instant after which the call
            must not be sent; required for call_tool.
        correlation_id: Optional correlation ID for tracing.
    """

    operation: EnumMCPClientOperation = Field(..., description="Client operation")
    target: ModelMCPClientTarget = Field(..., description="Call target")
    tool_name: str | None = Field(default=None, description="Tool to call")
    arguments: dict[str, object] = Field(
        default_factory=dict, description="Tool arguments"
    )
    send_cutoff: AwareDatetime | None = Field(
        default=None, description="Absolute instant after which the call is not sent"
    )
    correlation_id: UUID | None = Field(default=None, description="Tracing ID")

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    @model_validator(mode="after")
    def _check_operation_shape(self) -> Self:
        if self.operation is EnumMCPClientOperation.CALL_TOOL:
            if not self.tool_name:
                raise ValueError("call_tool requires tool_name")
            if self.send_cutoff is None:
                raise ValueError("call_tool requires send_cutoff")
        else:
            if self.tool_name is not None:
                raise ValueError(f"{self.operation.value} must not carry tool_name")
            if self.arguments:
                raise ValueError(f"{self.operation.value} must not carry arguments")
        return self


__all__ = ["ModelMCPClientRequest"]
