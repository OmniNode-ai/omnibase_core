# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Everything the pure module-entry check reads."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.enums.enum_module_entry_state import EnumModuleEntryState
from omnibase_core.models.nodes.no_utcnow_check.model_source_file import ModelSourceFile

__all__ = ["ModelModuleEntryCheckInput"]


class ModelModuleEntryCheckInput(BaseModel):
    """Command files, the state of each named module and the accepted list."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    files: list[ModelSourceFile] = Field(default_factory=list)
    scanned_packages: list[str]
    module_states: dict[str, EnumModuleEntryState] = Field(default_factory=dict)
    baseline_source: str = ""
