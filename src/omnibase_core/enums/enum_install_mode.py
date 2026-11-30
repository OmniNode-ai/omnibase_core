# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Persisted customer/developer install mode."""

from enum import StrEnum


class EnumInstallMode(StrEnum):
    """The checks and tooling needed by an ONEX installation."""

    CUSTOMER = "customer"
    DEVELOPER = "developer"


__all__ = ["EnumInstallMode"]
