# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""One ``python -m`` target and where it is written."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

__all__ = ["ModelModuleEntryTarget"]


class ModelModuleEntryTarget(BaseModel):
    """A module named by a command, with its file and line."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    path: str
    line: int
    module: str
