# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26770: the version is enforced on the release path only."""

import pytest

from omnibase_core.nodes.node_release_identity_check_compute.runtime_release_identity_check import (
    main,
)

from .conftest import cases, checkout

pytestmark = pytest.mark.unit


def _equal(tmp_path):
    return checkout(
        tmp_path / "repo", next(case for case in cases() if case["name"] == "equal")
    )


def test_branch_context_equal_version_passes(tmp_path):
    root = _equal(tmp_path)
    assert main(["--root", str(root), "--context", "branch", "src/example.py"]) == 0


def test_release_context_equal_version_is_refused(tmp_path):
    root = _equal(tmp_path)
    assert main(["--root", str(root), "--context", "release", "src/example.py"]) == 1


def test_default_context_stays_release(tmp_path):
    root = _equal(tmp_path)
    assert main(["--root", str(root), "src/example.py"]) == 1


def test_branch_context_still_reports_malformed_version(tmp_path):
    root = checkout(tmp_path / "repo", cases()[0])
    (root / "pyproject.toml").write_text('[project]\nversion = "not-a-version"\n')
    assert main(["--root", str(root), "--context", "branch", "src/example.py"]) == 2
