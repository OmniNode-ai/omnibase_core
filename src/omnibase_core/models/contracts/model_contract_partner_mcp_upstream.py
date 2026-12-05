# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Upstream timing of the ``partner_mcp`` block (OMN-26810)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ModelContractPartnerMcpUpstream(BaseModel):
    """Overlay id and the timing inputs of the per-tool timeout budget."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    settings_overlay: str = Field(
        ..., min_length=1, description="Overlay id read from the settings store."
    )
    connect_timeout_seconds: float = Field(
        ..., gt=0, description="Connect timeout of one attempt."
    )
    per_attempt_timeout_seconds: float = Field(
        ..., gt=0, description="One upstream attempt, connect included."
    )
    max_pacing_wait_seconds: float = Field(
        ..., gt=0, description="Longest total wait for pacing slots across a call."
    )
    overhead_seconds: float = Field(
        default=2.0,
        ge=0,
        description="Reserve for settings, claim, scrub and reply inside the budget.",
    )
