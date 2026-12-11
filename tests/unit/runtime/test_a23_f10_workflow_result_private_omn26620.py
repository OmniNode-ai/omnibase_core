# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-26620 Amendment 23 fixer f10, item 5: a run's workflow_result.json is this user's only.

A customer-path run (umask 002) found ``.onex_state/runs/<id>/workflow_result.json`` at 0664.
It holds the prompt's terminal and the answer. Failure modes: the file is created open to
others (W1); a file an earlier run left open is kept open on rewrite (W2).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from omnibase_core.runtime.runtime_local import RuntimeLocal

pytestmark = pytest.mark.unit


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_workflow_result_is_written_private(tmp_path: Path) -> None:
    """W1."""
    runtime = RuntimeLocal(
        workflow_path=tmp_path / "contract.yaml", state_root=tmp_path / "s"
    )
    old = os.umask(0o002)
    try:
        runtime._write_state()
    finally:
        os.umask(old)
    assert _mode(tmp_path / "s" / "workflow_result.json") == 0o600


def test_a_loose_workflow_result_is_tightened(tmp_path: Path) -> None:
    """W2."""
    (tmp_path / "s").mkdir()
    loose = tmp_path / "s" / "workflow_result.json"
    loose.write_text("{}")
    loose.chmod(0o664)
    RuntimeLocal(
        workflow_path=tmp_path / "contract.yaml", state_root=tmp_path / "s"
    )._write_state()
    assert _mode(loose) == 0o600
