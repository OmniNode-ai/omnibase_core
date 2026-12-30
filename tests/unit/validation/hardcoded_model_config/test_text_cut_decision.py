# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The one decision: is this written border of a slice a finding (OMN-28658)."""

from __future__ import annotations

import pytest

from omnibase_core.validation import checker_hardcoded_model_literals as checker

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("side", "value", "position_use", "identifier_value", "format_width", "expected"),
    [
        ("upper", 300, False, False, False, True),
        ("upper", 2, False, False, False, True),
        ("upper", 1, False, False, False, True),
        ("upper", 1, True, False, False, False),
        ("upper", 2, True, False, False, True),
        ("upper", 0, False, False, False, True),
        ("upper", -1, False, False, False, False),
        ("upper", -300, False, False, False, False),
        ("upper", 300, True, False, False, True),
        ("upper", 12, False, True, False, False),
        ("upper", 3, False, False, True, False),
        ("lower", -300, False, False, False, True),
        ("lower", -1, False, False, False, True),
        ("lower", -1, True, False, False, False),
        ("lower", -2, True, False, False, True),
        ("lower", 0, False, False, False, False),
        ("lower", 1, False, False, False, False),
        ("lower", 300, False, False, False, False),
        ("lower", -12, False, True, False, False),
        ("lower", -3, False, False, True, False),
    ],
)
def test_text_cut_border_decision(
    side: str,
    value: int,
    position_use: bool,
    identifier_value: bool,
    format_width: bool,
    expected: bool,
) -> None:
    assert (
        checker.border_is_finding(
            side=side,
            value=value,
            position_use=position_use,
            identifier_value=identifier_value,
            format_width=format_width,
        )
        is expected
    )
