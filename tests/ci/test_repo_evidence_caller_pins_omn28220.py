# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-28220: the Repo Evidence Gate caller installs a verifier that reads delivers."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

CALLER_PATH = (
    Path(__file__).resolve().parents[2]
    / ".github"
    / "workflows"
    / "call-repo-evidence-gate.yml"
)

# The first omnibase_core dev-merge tag whose receipt-gate declares
# DOD_VERIFY_START_BUDGET_S, which newer verifiers require on a hosted run.
FIRST_REUSABLE_WITH_START_BUDGET = "20261201095312"
# The first omnimarket dev-merge tag whose node_dod_verify reads delivers.
FIRST_VERIFIER_READING_DELIVERS = "20261207182058"


def test_caller_pins_read_delivers() -> None:
    job = yaml.safe_load(CALLER_PATH.read_text(encoding="utf-8"))["jobs"][
        "repo-evidence"
    ]
    inputs = dict(job["with"])
    reusable = re.search(r"@dev-(?P<stamp>[0-9]{14})-[0-9a-f]{12}$", job["uses"])
    verifier = re.fullmatch(
        r"dev-(?P<stamp>[0-9]{14})-[0-9a-f]{12}", inputs.pop("verifier-tag")
    )
    assert reusable is not None, job["uses"]
    assert verifier is not None, job["with"]["verifier-tag"]
    assert reusable["stamp"] >= FIRST_REUSABLE_WITH_START_BUDGET, job["uses"]
    assert verifier["stamp"] >= FIRST_VERIFIER_READING_DELIVERS, verifier.string
    assert inputs == {"evidence-source": "caller", "compare-with-occ": "false"}
