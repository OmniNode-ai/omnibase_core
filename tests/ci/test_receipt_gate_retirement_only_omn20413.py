# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-20413: the must-fail control exempts a retirement-only contract.

A contract that only withdraws bindings (supersedes_ac_binding) and keeps no
live criterion binds no check, so the merge-base control has nothing to fail.
The zero-bound-checks refusal must therefore exempt it, and still refuse any
other contract with zero bound checks.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

WORKFLOW = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "receipt-gate.yml"
).read_text()
REFUSAL = (
    "zero bound checks (evidence ids: none); nothing is bound, so nothing can fail"
)


def _zero_bound_block() -> str:
    start = WORKFLOW.index("# A retirement-only contract withdraws bindings")
    end = WORKFLOW.index(REFUSAL, start)
    return WORKFLOW[start:end]


def test_retirement_only_contract_is_exempt_from_zero_bound_refusal() -> None:
    block = _zero_bound_block()
    assert "supersedes_ac_binding" in block
    assert "retires and not live" in block
    assert "continue" in block


def test_zero_bound_refusal_still_fails_other_contracts() -> None:
    after = WORKFLOW[WORKFLOW.index(REFUSAL) :][:200]
    assert "failed=1" in after
