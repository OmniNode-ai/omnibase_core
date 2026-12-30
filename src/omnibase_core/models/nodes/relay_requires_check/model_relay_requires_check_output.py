# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The refusals of one relay_requires check."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

__all__ = ["ModelRelayRequiresCheckOutput"]


class ModelRelayRequiresCheckOutput(BaseModel):
    """Empty when every relayed row may be appended."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    refusals: tuple[str, ...] = ()
