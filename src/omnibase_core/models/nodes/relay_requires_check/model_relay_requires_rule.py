# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The declared relay_requires rule, as a ledger writer states it."""

from __future__ import annotations

from re import Pattern

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["ModelRelayRequiresRule"]


class ModelRelayRequiresRule(BaseModel):
    """Which rows are relays, and which effect and target each must name."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    rule_name: str = Field(validation_alias="rule_id")
    row_type: str
    trigger_cell: str
    effect_cell: str
    effects: tuple[str, ...]
    target_cell: str
    forbidden_targets: tuple[str, ...]
    target_pattern: Pattern[str]
    fix: str
    evaluator_module: str
    evaluator_function: str
