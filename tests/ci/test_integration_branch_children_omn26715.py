# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26715: the core integration branch holds the children merged into it.

An ancestry check against dev cannot be controlled at the merge base: the
integration branch already contains dev, so the base is its own ancestor and
the check passes there. The hosted proof of AC1 is therefore the content of the
merged children, which dev does not hold until they land.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]

# One artifact per child merged into the integration branch.
CHILD_ARTIFACTS = {
    "omnibase_core#2339 (OMN-17711)": "contracts/OMN-17711.yaml",
    "omnibase_core#2366 (OMN-26670)": "src/omnibase_core/nodes/node_consumer_install_check_effect/contract.yaml",
    "omnibase_core#2377 (OMN-21592)": ".github/workflows/consumer-check-reusable.yml",
}


@pytest.mark.parametrize("child", sorted(CHILD_ARTIFACTS))
def test_merged_child_artifact_is_present(child: str) -> None:
    assert (REPO / CHILD_ARTIFACTS[child]).is_file(), f"{child} is not on this branch"
