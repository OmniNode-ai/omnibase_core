# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""One row of the ``partner_mcp.tools`` list (OMN-26810)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.models.contracts.model_contract_partner_mcp_retry import (
    ModelContractPartnerMcpRetry,
)


class ModelContractPartnerMcpTool(BaseModel):
    """Maps one exposed MCP tool to one upstream tool."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    exposed_name: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Name of the matching ``mcp.tools`` entry; prefixed by partner.id.",
    )
    upstream_name: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Tool name on the partner's own MCP server.",
    )
    retry: ModelContractPartnerMcpRetry = Field(
        ..., description="Attempts, backoff and idempotency key of this tool."
    )
    redact_response_fields: list[str] = Field(
        default_factory=list,
        description="Response fields blanked before the reply is published.",
    )
