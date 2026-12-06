# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-26620 Amendment 23 fixer f14, item 3: the artifact store keeps its folders private.

The store holds onex's capture logs and handler results, which can carry prompts.
Failure mode caught: a shard folder (``artifacts/ab/``) or the store root created 0775
under a umask of 002, or a stored file left readable by others.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from omnibase_core.artifacts.artifact_store import (
    ARTIFACT_STORE_ROOT_ENV,
    ArtifactStore,
)

pytestmark = pytest.mark.unit


def test_a_stored_artifact_and_its_folders_are_this_users_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "state" / "artifacts"
    monkeypatch.setenv(ARTIFACT_STORE_ROOT_ENV, str(root))
    before = os.umask(0o002)
    try:
        ArtifactStore().write_blob(
            b"the prompt",
            media_type="text/plain",
            artifact_kind="runtime_capture_log",
            source_system="onex_cli",
            scope_ref="node_delegate_skill_orchestrator",
            correlation_id="f14",
        )
    finally:
        os.umask(before)
    found = list((tmp_path / "state").rglob("*"))
    files = [p for p in found if p.is_file()]
    assert files, "nothing was stored"  # the instrument sees the write
    loose = [
        f"{oct(stat.S_IMODE(p.stat().st_mode))} {p}"
        for p in [tmp_path / "state", *found]
        if stat.S_IMODE(p.stat().st_mode) != (0o700 if p.is_dir() else 0o600)
    ]
    assert loose == []
