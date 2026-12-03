# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Transport kinds an MCP client target may use."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper


@unique
class EnumMCPClientTransportKind(UtilStrValueHelper, str, Enum):
    """Transport used to reach a partner MCP server."""

    STREAMABLE_HTTP = "streamable_http"
    SSE = "sse"
    STDIO = "stdio"


__all__ = ["EnumMCPClientTransportKind"]
