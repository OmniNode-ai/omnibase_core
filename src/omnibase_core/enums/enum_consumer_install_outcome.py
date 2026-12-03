# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Typed outcome kinds of a consumer install check setup failure (OMN-26670)."""

from enum import Enum, unique

from omnibase_core.enums.enum_str_enum_base import UtilStrValueHelper

__all__ = ["EnumConsumerInstallOutcome"]


@unique
class EnumConsumerInstallOutcome(UtilStrValueHelper, str, Enum):
    """Why a consumer could not be checked before any import ran."""

    SETUP_FAILED = "setup-failed"
    CANDIDATE_NOT_INSTALLED = "candidate-not-installed"
