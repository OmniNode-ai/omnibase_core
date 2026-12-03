# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Egress refusals an MCP client call can end in."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper


@unique
class EnumMCPClientRefusal(UtilStrValueHelper, str, Enum):
    """Reason the client refused to send or accept a call."""

    TARGET_NOT_ALLOWED = "target_not_allowed"
    SEND_CUTOFF_PASSED = "send_cutoff_passed"
    RESPONSE_TOO_LARGE = "response_too_large"
    AUTH_UNAVAILABLE = "auth_unavailable"


__all__ = ["EnumMCPClientRefusal"]
