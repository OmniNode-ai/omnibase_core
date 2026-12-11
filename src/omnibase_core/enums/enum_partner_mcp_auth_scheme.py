# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""How a partner MCP adapter authenticates to its upstream (OMN-26810)."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper


@unique
class EnumPartnerMcpAuthScheme(UtilStrValueHelper, str, Enum):
    """Authentication scheme of the ``partner_mcp.auth`` block.

    - NONE: no credential is sent
    - BEARER: ``Authorization: Bearer <secret>``
    - HEADER: the secret is sent in a named header
    """

    NONE = "none"
    BEARER = "bearer"
    HEADER = "header"


__all__ = ["EnumPartnerMcpAuthScheme"]
