# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Access class of an MCP tool entry in a node contract (OMN-26811)."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper


@unique
class EnumMcpToolAccessClass(UtilStrValueHelper, str, Enum):
    """What a tool invocation may do to the system it reaches.

    - READ: observes state and changes nothing
    - WRITE: creates or changes state and can be corrected
    - DESTRUCTIVE: removes or irreversibly changes state
    """

    READ = "read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"


__all__ = ["EnumMcpToolAccessClass"]
