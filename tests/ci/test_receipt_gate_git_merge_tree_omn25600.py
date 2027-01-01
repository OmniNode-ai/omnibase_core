# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The evidence job's bound checks run a git with 'merge-tree --write-tree' (OMN-25600).

The runner image ships git 2.34.1 and 'git merge-tree --write-tree' needs 2.38, so
a caller's bound test that calls it failed in dod-verify and passed everywhere
else. These tests run the workflow's own step script against an old git and
stand-ins for apt-get and dpkg, then resolve git the way a later step's check does.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from omnibase_core.validators.no_unguarded_git_subprocess import scrub_git_location_env

pytestmark = pytest.mark.unit

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "receipt-gate.yml"
)
GIT_STEP = "Ensure git supports 'merge-tree --write-tree' (>= 2.38)"
HEAD_STEP = "Verify the contract at the PR head"
CONTROL_STEP = "Must-fail control at the merge base"
NEW_VERSION = "2.99.0"


def _steps() -> list[dict[str, Any]]:
    data: dict[Any, Any] = yaml.safe_load(WORKFLOW_PATH.read_text())
    steps: list[dict[str, Any]] = data["jobs"]["dod-verify"]["steps"]
    return steps


def _step(name: str) -> dict[str, Any]:
    return next(s for s in _steps() if s.get("name") == name)


def _tool(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _run_step(tmp_path: Path, system_version: str) -> tuple[dict[str, str], str]:
    """Run the step, then apply GITHUB_PATH and GITHUB_ENV as the runner does."""
    bin_dir = tmp_path / "bin"
    _tool(bin_dir / "git", f"echo 'git version {system_version}'\n")
    _tool(
        bin_dir / "apt-get",
        'for a in "$@"; do\n  [ "$a" = download ] && : > git_stand_in.deb\ndone\nexit 0\n',
    )
    # 'dpkg -x <deb> <root>': lay down a newer git that reports its exec path.
    _tool(
        bin_dir / "dpkg",
        'mkdir -p "$3/usr/bin" "$3/usr/lib/git-core"\n'
        "printf '%s\\n' '#!/bin/sh' "
        f"'echo \"git version {NEW_VERSION} exec=$GIT_EXEC_PATH\"' "
        '> "$3/usr/bin/git"\n'
        'chmod +x "$3/usr/bin/git"\n',
    )
    github_path = tmp_path / "github_path"
    github_env = tmp_path / "github_env"
    github_path.touch()
    github_env.touch()
    base_path = f"{bin_dir}:/usr/bin:/bin"
    result = subprocess.run(
        ["bash", "-c", str(_step(GIT_STEP)["run"])],
        env={
            "PATH": base_path,
            "GITHUB_PATH": str(github_path),
            "GITHUB_ENV": str(github_env),
            "RUNNER_TEMP": str(tmp_path / "runner"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    env = {"PATH": base_path}
    for added in github_path.read_text().splitlines():
        env["PATH"] = f"{added}:{env['PATH']}"
    for line in github_env.read_text().splitlines():
        key, _, value = line.partition("=")
        env[key] = value
    return env, result.stdout


def _check(command: str, env: dict[str, str]) -> str:
    """Run a command the way node_dod_verify runs a bound check."""
    return subprocess.run(
        ["bash", "-o", "pipefail", "-c", command],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_a_check_after_an_old_runner_git_gets_the_new_git_and_its_helpers(
    tmp_path: Path,
) -> None:
    env, out = _run_step(tmp_path, "2.34.1")
    assert "portable git installed" in out
    exec_path = str(tmp_path / "runner" / "portable-git")
    for check_env in (env, scrub_git_location_env(env)):
        seen = _check("git --version", check_env)
        assert f"git version {NEW_VERSION}" in seen
        assert f"exec={exec_path}" in seen
    # A test fixture that clears GIT_* still reaches the matching helpers.
    bare = {"PATH": env["PATH"]}
    assert f"exec={exec_path}" in _check("git --version", bare)


def test_a_runner_git_that_already_supports_write_tree_is_kept(tmp_path: Path) -> None:
    env, out = _run_step(tmp_path, "2.38.0")
    assert "already supports --write-tree" in out
    assert "GIT_EXEC_PATH" not in env
    assert "git version 2.38.0" in _check("git --version", env)


def test_the_step_runs_before_both_verdicts_under_the_head_step_condition() -> None:
    names = [s.get("name") for s in _steps()]
    assert names.index(GIT_STEP) < names.index(HEAD_STEP) < names.index(CONTROL_STEP)
    condition = _step(GIT_STEP)["if"]
    assert condition == f"runner.os == 'Linux' && {_step(HEAD_STEP)['if']}"


def test_no_later_step_replaces_the_path_the_step_set() -> None:
    steps = _steps()
    start = [s.get("name") for s in steps].index(GIT_STEP)
    replaced = re.compile(r"(^|[;&\s])(export\s+)?(PATH|GIT_EXEC_PATH)=", re.MULTILINE)
    for step in steps[start + 1 :]:
        assert not replaced.search(str(step.get("run", ""))), step["name"]
        assert not {"PATH", "GIT_EXEC_PATH"} & set(step.get("env", {})), step["name"]


def test_the_shadow_verdict_names_the_step_when_it_refuses() -> None:
    summary = str(_step("Summarise")["run"])
    step_id = str(_step(GIT_STEP)["id"])
    assert re.search(rf"for step_id in [^\n]*\b{step_id}\b", summary)
