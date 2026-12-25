# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""What the runtime found out about one ``python -m`` target."""

from __future__ import annotations

from enum import StrEnum, unique

__all__ = ["EnumModuleEntryState"]


@unique
class EnumModuleEntryState(StrEnum):
    """State of a module in the installed packages the check reads."""

    HAS_ENTRY = "has_entry"
    NO_ENTRY = "no_entry"
    NOT_JUDGED = "not_judged"
