# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""One ledger row reduced to its type and cells."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

__all__ = ["ModelRelayRow"]


class ModelRelayRow(BaseModel):
    """A row type with every value each cell key was given."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    row_type: str
    cells: dict[str, tuple[str, ...]]
