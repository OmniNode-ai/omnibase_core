# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Where a partner MCP adapter's upstream lives (OMN-26810)."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper


@unique
class EnumPartnerMcpEgressDestination(UtilStrValueHelper, str, Enum):
    """Egress destination of the ``partner_mcp.egress`` block.

    - LAB: the upstream is inside the lab network
    - EXTERNAL: the upstream is outside it; refused in adapter contract version 1
    """

    LAB = "lab"
    EXTERNAL = "external"


__all__ = ["EnumPartnerMcpEgressDestination"]
