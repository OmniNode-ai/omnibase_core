# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Partner identity of the ``partner_mcp`` block (OMN-26810)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ModelContractPartnerMcpIdentity(BaseModel):
    """Who the partner is; the id prefixes every exposed tool name."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    id: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Partner id; prefixes every exposed tool name.",
    )
    display_name: str = Field(..., min_length=1, description="Human-readable name.")
