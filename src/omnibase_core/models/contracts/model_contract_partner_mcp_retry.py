# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Retry policy of one partner MCP tool row (OMN-26810)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ModelContractPartnerMcpRetry(BaseModel):
    """Attempts and backoff for one upstream tool call."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    max_attempts: int = Field(
        ..., ge=1, le=5, description="Upstream attempts per call, 1 to 5."
    )
    backoff_seconds: float = Field(
        ..., ge=0, description="Wait between two attempts, in seconds."
    )
    idempotency_key_field: str | None = Field(
        ...,
        description="Request field carrying an idempotency key; null in version 1.",
    )
