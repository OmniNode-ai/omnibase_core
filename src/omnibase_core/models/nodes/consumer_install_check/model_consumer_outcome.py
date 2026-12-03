# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The outcome of checking one consumer (OMN-26670)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.enums.enum_consumer_install_outcome import (
    EnumConsumerInstallOutcome,
)
from omnibase_core.models.nodes.consumer_install_check.model_consumer_finding import (
    ModelConsumerFinding,
)


class ModelConsumerOutcome(BaseModel):
    """What one consumer checkout did against the candidate."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    consumer: str
    ref: str
    resolved_sha: str = Field(
        default="", description="Commit the consumer checkout resolved to"
    )
    entry_points_imported: int = Field(ge=0)
    tests_collected: int = Field(ge=0)
    elapsed_seconds: float = Field(ge=0)
    findings: tuple[ModelConsumerFinding, ...] = ()
    setup_error: str = Field(
        default="",
        description="Set when checkout, venv or install failed before any import",
    )
    outcome_kind: EnumConsumerInstallOutcome | None = Field(
        default=None,
        description="Typed reason when setup_error is set; candidate-not-installed names the distribution in setup_error",
    )
    stage_seconds: dict[str, float] = Field(
        default_factory=dict,
        description="Seconds per stage, for the added-time measurement",
    )
    smoke_summary: str = Field(
        default="",
        description="The consumer's own smoke script summary line, when it ran",
    )
