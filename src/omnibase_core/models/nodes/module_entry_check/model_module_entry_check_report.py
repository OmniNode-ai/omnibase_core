# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The typed result of the module-entry check."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from omnibase_core.models.nodes.module_entry_check.model_module_entry_target import (
    ModelModuleEntryTarget,
)

__all__ = ["ModelModuleEntryCheckReport"]


class ModelModuleEntryCheckReport(BaseModel):
    """Targets judged, not judged and refused, plus what is wrong with the list."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    judged: int
    not_judged: tuple[ModelModuleEntryTarget, ...] = ()
    refused: tuple[ModelModuleEntryTarget, ...] = ()
    listed: tuple[ModelModuleEntryTarget, ...] = ()
    stale: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        """A run passes only when nothing new, stale or unreadable is left."""
        return not (self.refused or self.stale or self.problems)
