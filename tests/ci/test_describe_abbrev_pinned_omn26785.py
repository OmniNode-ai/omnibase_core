# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26785: the built version string does not depend on the building host.

hatch-vcs runs the configured ``git describe`` command. Without ``--abbrev`` git
sizes the hex suffix by the repository's object count, so two hosts building the
same commit render ``+g6b3bad5`` and ``+g6b3bad5d9`` and each reinstalls the
package against a lock that carries the other. The locks carry eight hex digits.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from omnibase_core.validators.no_unguarded_git_subprocess import scrub_git_location_env

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_ABBREV = 8


def _describe_command() -> list[str]:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    raw = data["tool"]["hatch"]["version"]["raw-options"]
    return list(raw["git_describe_command"])


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        env=scrub_git_location_env(),
        check=True,
        capture_output=True,
    )


def _describe(root: Path, command: list[str]) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *command[1:]],
        env=scrub_git_location_env(),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    (root / "f").write_text("1\n", encoding="utf-8")
    _git(root, "add", "f")
    _git(root, "commit", "-q", "-m", "one")
    _git(root, "tag", "v0.0.1")
    (root / "f").write_text("2\n", encoding="utf-8")
    _git(root, "commit", "-q", "-am", "two")


def test_describe_command_pins_the_lock_abbreviation() -> None:
    assert f"--abbrev={LOCK_ABBREV}" in _describe_command()


def test_describe_output_carries_the_lock_hex_length(tmp_path: Path) -> None:
    _commit_repo(tmp_path)
    out = _describe(tmp_path, _describe_command())
    match = re.fullmatch(r"v0\.0\.1-1-g([0-9a-f]+)", out)
    assert match, out
    assert len(match.group(1)) == LOCK_ABBREV


def test_describe_output_is_stable_across_host_core_abbrev(tmp_path: Path) -> None:
    """A host whose core.abbrev differs (a larger repository) renders the same string."""
    _commit_repo(tmp_path)
    command = _describe_command()
    outputs = set()
    for host_abbrev in ("4", "7", "12", "auto"):
        _git(tmp_path, "config", "core.abbrev", host_abbrev)
        outputs.add(_describe(tmp_path, command))
    assert len(outputs) == 1, outputs
