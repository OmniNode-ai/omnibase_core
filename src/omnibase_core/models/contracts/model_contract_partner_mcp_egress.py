# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Egress limits of the ``partner_mcp`` block (OMN-26810)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.enums.enum_partner_mcp_egress_destination import (
    EnumPartnerMcpEgressDestination,
)


class ModelContractPartnerMcpEgress(BaseModel):
    """Destination class and size bounds of upstream traffic."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    destination: EnumPartnerMcpEgressDestination = Field(
        ..., description="lab or external; version 1 refuses external."
    )
    max_request_bytes: int = Field(..., gt=0, description="Largest request body.")
    max_response_bytes: int = Field(..., gt=0, description="Largest response body.")
