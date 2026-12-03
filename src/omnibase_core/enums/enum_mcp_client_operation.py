# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Operations an MCP client request can carry."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper


@unique
class EnumMCPClientOperation(UtilStrValueHelper, str, Enum):
    """MCP client operation."""

    INITIALIZE = "initialize"
    LIST_TOOLS = "list_tools"
    CALL_TOOL = "call_tool"


__all__ = ["EnumMCPClientOperation"]
