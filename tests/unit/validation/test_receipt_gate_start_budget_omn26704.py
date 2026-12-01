# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The receipt gate declares the verifier's start-command budget.

A hosted omnimarket verifier cut on or after 2026-11-26 refuses to start any
check unless DOD_VERIFY_START_BUDGET_S is declared (no code default): the head
verification then ends DISPATCH_BUDGET_NOT_DECLARED. The gate job must declare a
budget below the verifier's 600 s dispatch deadline for every caller.
"""

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[3] / ".github" / "workflows" / "receipt-gate.yml"
)
DISPATCH_DEADLINE_S = 600


def test_dod_verify_job_declares_start_budget_below_dispatch_deadline() -> None:
    data = yaml.safe_load(WORKFLOW_PATH.read_text())
    env = data["jobs"]["dod-verify"]["env"]
    assert "DOD_VERIFY_START_BUDGET_S" in env, "no start budget declared"
    budget = float(env["DOD_VERIFY_START_BUDGET_S"])
    assert 0 < budget < DISPATCH_DEADLINE_S
