# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Outcomes of an MCP client call."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper


@unique
class EnumMCPClientOutcome(UtilStrValueHelper, str, Enum):
    """Outcome of an MCP client call."""

    OK = "ok"
    REFUSED = "refused"
    ERROR = "error"
    TIMEOUT = "timeout"


__all__ = ["EnumMCPClientOutcome"]
