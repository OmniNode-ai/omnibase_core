# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""MCP client target model: where a call goes and how it authenticates."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from omnibase_core.enums.enum_mcp_client_transport_kind import (
    EnumMCPClientTransportKind,
)


class ModelMCPClientTarget(BaseModel):
    """Partner MCP server target.

    Attributes:
        name: Partner label.
        transport_kind: Transport used to reach the server.
        endpoint: URL (http/sse) or command (stdio).
        auth_value: Credential; a SecretStr, never serialized in clear.
        max_response_bytes: Required positive cap on response size.
    """

    name: str = Field(..., min_length=1, description="Partner label")
    transport_kind: EnumMCPClientTransportKind = Field(
        ..., description="Transport used to reach the server"
    )
    endpoint: str = Field(
        ..., min_length=1, description="URL (http/sse) or command (stdio)"
    )
    auth_value: SecretStr | None = Field(
        default=None, description="Credential; never serialized in clear"
    )
    max_response_bytes: int = Field(
        ..., gt=0, description="Maximum accepted response size in bytes"
    )

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)


__all__ = ["ModelMCPClientTarget"]
