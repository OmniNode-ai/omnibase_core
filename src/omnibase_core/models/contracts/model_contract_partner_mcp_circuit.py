# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Circuit breaker of the ``partner_mcp`` block (OMN-26810)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ModelContractPartnerMcpCircuit(BaseModel):
    """Open after N consecutive unavailable calls, then let one through."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    open_after_failures: int = Field(
        ..., ge=1, description="Consecutive unavailable calls that open the circuit."
    )
    open_seconds: float = Field(
        ..., gt=0, description="Refuse fast for this long, then admit one call."
    )
