# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The pg_tools step names its PostgreSQL 16 tools source when the runner image has them (OMN-27697)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "receipt-gate.yml"
)
PG_TOOLS_STEP = "Provide the PostgreSQL 16 server tools"
SOURCE_LINE = "PostgreSQL 16 server tools source: preinstalled in the runner image"


def _script() -> str:
    data: dict[Any, Any] = yaml.safe_load(WORKFLOW_PATH.read_text())
    steps = data["jobs"]["dod-verify"]["steps"]
    return str(next(s for s in steps if s.get("name") == PG_TOOLS_STEP)["run"])


def _run_preinstalled(tmp_path: Path, lock_text: str | None) -> str:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("initdb", "pg_ctl", "psql"):
        path = bin_dir / tool
        path.write_text("#!/bin/sh\necho '" + tool + " (PostgreSQL) 16.4'\n")
        path.chmod(0o755)
    lock = tmp_path / "runner-image.lock.json"
    if lock_text is not None:
        lock.write_text(lock_text)
    script = _script().replace("/usr/lib/postgresql/16/bin", str(bin_dir))
    script = script.replace("/etc/omni/runner-image.lock.json", str(lock))
    github_path = tmp_path / "github_path"
    result = subprocess.run(
        ["bash", "-c", script],
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "GITHUB_PATH": str(github_path),
            "RUNNER_TEMP": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert str(bin_dir) in github_path.read_text()
    return result.stdout


def test_preinstalled_tools_print_their_source_with_the_image_version(
    tmp_path: Path,
) -> None:
    out = _run_preinstalled(tmp_path, '{\n  "image_version": 17\n}\n')
    assert SOURCE_LINE in out
    assert "image_version 17" in out


def test_preinstalled_tools_print_their_source_when_the_lock_is_unreadable(
    tmp_path: Path,
) -> None:
    out = _run_preinstalled(tmp_path, None)
    assert SOURCE_LINE in out


def test_fallback_branches_and_the_final_version_check_are_kept() -> None:
    script = _script()
    assert "Installed PostgreSQL 16 server tools with sudo apt-get" in script
    assert "Extracted PostgreSQL 16 server tools into" in script
    assert "cannot be installed" in script
    assert "'PostgreSQL\\) 16\\.'" in script
