# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Why policy.yaml may name one site as exempt from the OMN-20295 gate."""

from __future__ import annotations

from enum import StrEnum


class EnumDirectModelCallExemptionReason(StrEnum):
    """The closed set of reasons a named site may carry."""

    STUBBED_TEST = "stubbed_test"
    """A test whose endpoint is a local stub, a fake transport, unset or unreachable."""

    OUTSIDE_PRODUCT = "outside_product"
    """A benchmark, experiment or operator script."""

    DELEGATION = "delegation"
    """Code that is itself part of delegation."""

    READ_ONLY_ADDRESS = "read_only_address"
    """Reads a health or model list address and sends no prompt."""


__all__ = ["EnumDirectModelCallExemptionReason"]
