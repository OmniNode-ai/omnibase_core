# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The rule and the rows to judge against it."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from omnibase_core.models.nodes.relay_requires_check.model_relay_requires_rule import (
    ModelRelayRequiresRule,
)
from omnibase_core.models.nodes.relay_requires_check.model_relay_row import (
    ModelRelayRow,
)

__all__ = ["ModelRelayRequiresCheckInput"]


class ModelRelayRequiresCheckInput(BaseModel):
    """One rule and the rows a writer is about to append."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    rule: ModelRelayRequiresRule
    rows: tuple[ModelRelayRow, ...]
