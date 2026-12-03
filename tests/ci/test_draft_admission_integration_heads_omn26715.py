# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26715: the draft admission gate keeps ordinary drafts out and admits integration/ heads.

The OMN-16215 gate test file is unchanged by this branch, so it passes at the
merge base and cannot serve as a failing control. This module is new, so it
fails at the merge base (the file is absent) and passes at the head.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

CI_PATH = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"


@pytest.mark.parametrize("job_id", ["test-parallel", "tests-integration"])
def test_draft_arm_kept_and_integration_heads_admitted(job_id: str) -> None:
    jobs = yaml.safe_load(CI_PATH.read_text(encoding="utf-8"))["jobs"]
    condition = " ".join(str(jobs[job_id]["if"]).split())
    assert "!github.event.pull_request.draft" in condition
    assert "startsWith(github.head_ref, 'integration/')" in condition
    # The admission is an alternative inside the draft arm, not a replacement.
    assert condition.index("!github.event.pull_request.draft") < condition.index(
        "startsWith(github.head_ref, 'integration/')"
    )
