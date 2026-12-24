# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The receipt gate grades a merge_group run instead of refusing it (OMN-28276).

A ``merge_group`` event carries no ``pull_request`` payload: only the queue's
head ref, which names the pull request. The guard step reads that pull request's
head repository, title and commits, applies the same fork refusal as on a pull
request, and hands the facts to the steps that grade the evidence. Each step
runs as the bash the runner executes, with ``gh`` replaced by a shim.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "receipt-gate.yml"
)
GUARD_STEP = "Refuse anything but a same-repository pull request"
HEAD_SHA = "a" * 40
BASE_SHA = "b" * 40
QUEUE_REF = f"refs/heads/gh-readonly-queue/dev/pr-42-{'c' * 40}"
TITLE = "fix: grade the queue (OMN-90301)"


def _steps() -> list[dict[str, Any]]:
    return yaml.safe_load(WORKFLOW_PATH.read_text())["jobs"]["dod-verify"]["steps"]


def _step(name: str) -> dict[str, Any]:
    return next(s for s in _steps() if s.get("name") == name)


def _pull_request(
    *, repository: str | None = "o/r", title: str = TITLE, head_sha: str = HEAD_SHA
) -> str:
    return json.dumps(
        {
            "title": title,
            "head": {
                "sha": head_sha,
                "repo": None if repository is None else {"full_name": repository},
            },
            "base": {"sha": BASE_SHA},
        }
    )


def _run_guard(
    tmp_path: Path, *, head_ref: str = QUEUE_REF, api: str | None = None
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    """Run the guard as on a merge_group event; ``api=None`` is an unreadable PR."""
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    gh = shim_dir / "gh"
    gh.write_text(
        "#!/bin/bash\n"
        '[ "$*" = "api repos/o/r/pulls/42" ] || exit 99\n'
        '[ -n "$FAKE_PULL" ] || exit 1\n'
        'printf "%s\\n" "$FAKE_PULL"\n'
    )
    gh.chmod(0o755)
    output = tmp_path / "github_output.txt"
    output.write_text("")
    result = subprocess.run(
        ["/bin/bash", "-c", _step(GUARD_STEP)["run"]],
        env={
            "PATH": f"{shim_dir}:/usr/bin:/bin:/opt/homebrew/bin",
            "GITHUB_OUTPUT": str(output),
            "GH_TOKEN": "t",
            "EVENT_NAME": "merge_group",
            "HEAD_REPOSITORY": "",
            "CALLER_REPOSITORY": "o/r",
            "COMPARE_WITH_OCC": "false",
            "EVIDENCE_SOURCE": "caller",
            "MERGE_GROUP_HEAD_REF": head_ref,
            "FAKE_PULL": api or "",
        },
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    return result, outputs


def test_merge_group_event_reads_the_resolved_pull_request(tmp_path: Path) -> None:
    result, outputs = _run_guard(tmp_path, api=_pull_request())
    assert result.returncode == 0, result.stdout + result.stderr
    assert outputs == {"head_sha": HEAD_SHA, "base_sha": BASE_SHA, "title": TITLE}


def test_merge_group_title_cannot_add_an_output(tmp_path: Path) -> None:
    result, outputs = _run_guard(
        tmp_path, api=_pull_request(title=f"x\nhead_sha={'d' * 40}")
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert outputs["head_sha"] == HEAD_SHA


def test_merge_group_guard_is_wired_to_the_event_and_the_token() -> None:
    env = _step(GUARD_STEP)["env"]
    assert env["MERGE_GROUP_HEAD_REF"] == "${{ github.event.merge_group.head_ref }}"
    assert env["GH_TOKEN"] == "${{ github.token }}"


@pytest.mark.parametrize(
    ("payload", "output", "keys"),
    [
        ("title", "title", ("PR_TITLE",)),
        ("head.sha", "head_sha", ("HEAD_SHA",)),
        ("base.sha", "base_sha", ("BASE_SHA",)),
    ],
)
def test_merge_group_facts_reach_every_grading_step(
    payload: str, output: str, keys: tuple[str, ...]
) -> None:
    """No step after the guard may read a payload a merge_group event lacks."""
    expected = (
        f"${{{{ github.event.pull_request.{payload} "
        f"|| steps.same_repo.outputs.{output} }}}}"
    )
    steps = _steps()
    after_guard = steps[[s.get("name") for s in steps].index(GUARD_STEP) + 1 :]
    seen = 0
    for step in after_guard:
        values = {**step.get("env", {}), **step.get("with", {})}
        for key, value in values.items():
            if key in keys or f"pull_request.{payload}" in str(value):
                assert value == expected, (step["name"], key)
                seen += 1
    assert seen >= 3


def test_merge_group_title_is_graded_for_its_tickets(tmp_path: Path) -> None:
    _, outputs = _run_guard(tmp_path, api=_pull_request())
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    result = subprocess.run(
        ["/bin/bash", "-c", _step("Resolve the cited tickets")["run"]],
        env={
            "PATH": "/usr/bin:/bin",
            "PR_TITLE": outputs["title"],
            "RUNNER_TEMP": str(runner_temp),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (runner_temp / "dod" / "tickets.txt").read_text() == "OMN-90301\n"


@pytest.mark.parametrize(
    "head_ref", ["", "refs/heads/dev", "refs/heads/gh-readonly-queue/dev/pr-x-abc"]
)
def test_merge_group_without_a_pull_request_number_is_refused(
    tmp_path: Path, head_ref: str
) -> None:
    result, outputs = _run_guard(tmp_path, head_ref=head_ref, api=_pull_request())
    assert result.returncode == 1
    assert "names no pull request" in result.stdout
    assert outputs == {}


def test_merge_group_with_an_unreadable_pull_request_is_refused(
    tmp_path: Path,
) -> None:
    result, outputs = _run_guard(tmp_path, api=None)
    assert result.returncode == 1
    assert "pull request #42 cannot be read" in result.stdout
    assert outputs == {}


@pytest.mark.parametrize("repository", ["fork/r", None])
def test_merge_group_with_a_fork_head_is_refused(
    tmp_path: Path, repository: str | None
) -> None:
    result, outputs = _run_guard(tmp_path, api=_pull_request(repository=repository))
    assert result.returncode == 1
    assert "fork heads are refused" in result.stdout
    assert outputs == {}


def test_merge_group_with_no_head_commit_is_refused(tmp_path: Path) -> None:
    result, outputs = _run_guard(tmp_path, api=_pull_request(head_sha=""))
    assert result.returncode == 1
    assert "no head or base commit" in result.stdout
    assert outputs == {}
