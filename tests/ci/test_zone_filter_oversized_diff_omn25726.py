# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The reusable zone-filter must list a PR's own files, never the base drift (OMN-25726).

``.github/workflows/zone-filter.yml`` computes the changed-file list on a
``pull_request`` run and hands it to the classifier step through a file
under ``$RUNNER_TEMP``, not through one environment string. The runner
checks out the PR's *merge* commit, and the step diffed ``base.sha...HEAD``
where ``base.sha`` is the base tip recorded at the PR's last event. For a
PR whose base has since moved on, that diff holds every file the base
branch changed in between, not only the PR's own. Past 128 KiB (the
kernel's limit for one environment string) the classifier step cannot
start at all: bash fails with "Argument list too long", the required
check reads red, and it stays red on every re-run until the PR is rebased.

These tests run the workflow's real "Compute changed files" step in a
throwaway git repository that reproduces that shape, so they fail on a
step that diffs against the drifted merge commit and pass on one that
diffs the PR's own head.
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

from omnibase_core.validators.no_unguarded_git_subprocess import (
    scrub_git_location_env,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
REUSABLE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "zone-filter.yml"

# One environment string may not exceed 128 KiB (MAX_ARG_STRLEN), so the file
# list that reaches the classifier step has to stay below it.
ENV_STRING_LIMIT = 131072
LONG_NAME = "x" * 200

# A full replacement environment, passed through the repo's git scrub: nothing
# is inherited from the invoking process, so a hook's GIT_DIR / GIT_WORK_TREE
# can never redirect these repositories onto the real worktree.
BASE_ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "LC_ALL": "C",
    "HOME": "/nonexistent",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


@dataclass(frozen=True)
class DiffRun:
    outputs: dict[str, str]
    listed: str
    repo: Path


def _steps() -> list[dict[str, Any]]:
    workflow = yaml.safe_load(REUSABLE_WORKFLOW.read_text())
    return [dict(step) for step in workflow["jobs"]["classify"]["steps"]]


def _diff_step() -> dict[str, Any]:
    for step in _steps():
        if step.get("id") == "diff":
            return step
    raise AssertionError("zone-filter.yml classify job has no step with id 'diff'")


def _render(text: str, contexts: dict[str, str]) -> str:
    """Resolve the ``${{ ... }}`` expressions the step uses against the PR event."""

    def _sub(match: re.Match[str]) -> str:
        expression = match.group(1).strip()
        return contexts.get(expression, "")

    return re.sub(r"\$\{\{(.*?)\}\}", _sub, text)


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=repo,
        env=scrub_git_location_env(BASE_ENV),
        text=True,
        capture_output=True,
        check=True,
    )
    return done.stdout.strip()


def _commit_files(repo: Path, paths: list[str], message: str) -> str:
    for rel in paths:
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{rel}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _run_diff_step(
    tmp_path: Path, *, pr_files: list[str], base_drift_files: list[str]
) -> DiffRun:
    """Build a PR whose base drifted, run the real step, return its outputs and listed files."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "dev")
    old_base = _commit_files(repo, ["README.md"], "base at PR open")

    _git(repo, "checkout", "-q", "-b", "pr", old_base)
    pr_head = _commit_files(repo, pr_files, "the pull request")

    _git(repo, "checkout", "-q", "dev")
    _commit_files(repo, base_drift_files, "base moves on")

    # The runner checks out the merge of the PR into the CURRENT base tip.
    _git(repo, "checkout", "-q", "--detach", "dev")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge ref", pr_head)

    contexts = {
        "github.event_name": "pull_request",
        "github.event.pull_request.base.sha": old_base,
        "github.event.pull_request.head.sha": pr_head,
        "github.event.before": "",
        "github.sha": _git(repo, "rev-parse", "HEAD"),
    }
    return _execute_diff_step(tmp_path, repo, contexts)


def _execute_diff_step(tmp_path: Path, repo: Path, contexts: dict[str, str]) -> DiffRun:
    """Run the real diff step from a given contexts dict in ``repo``."""
    github_output = tmp_path / "github_output"
    github_output.write_text("")
    step = _diff_step()
    env = {
        **scrub_git_location_env(BASE_ENV),
        **{k: _render(str(v), contexts) for k, v in (step.get("env") or {}).items()},
        "GITHUB_OUTPUT": str(github_output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "step_summary"),
        "RUNNER_TEMP": str(tmp_path),
    }
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", _render(str(step["run"]), contexts)],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    outputs: dict[str, str] = {}
    for line in github_output.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            outputs[key] = value
    changed_files_path = outputs.get("changed_files_path")
    if not changed_files_path:
        raise AssertionError("the diff step wrote no changed_files_path output")
    return DiffRun(
        outputs=outputs, listed=Path(changed_files_path).read_text(), repo=repo
    )


def _run_classify_step(tmp_path: Path, run: DiffRun) -> str:
    """Stage the classifier and run the real zone step, returning its docs_only value."""
    repo = run.repo
    for rel in (
        "scripts/zone_diff_filter.py",
        "src/omnibase_core/enums/enum_file_zone.py",
        "src/omnibase_core/validation/zone_classifier.py",
    ):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO_ROOT / rel).read_bytes())
    contexts = {
        "inputs.use-local-classifier": "true",
        "steps.diff.outputs.changed_files_path": run.outputs["changed_files_path"],
    }
    stage_step = next(
        step
        for step in _steps()
        if step.get("name") == "Stage classifier as standalone module"
    )
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", _render(str(stage_step["run"]), contexts)],
        cwd=repo,
        env=scrub_git_location_env(BASE_ENV),
        text=True,
        capture_output=True,
        check=True,
    )
    zone_step = next(step for step in _steps() if step.get("id") == "zone")
    github_output = tmp_path / "classify_github_output"
    github_output.write_text("")
    python_dir = str(Path(sys.executable).parent)
    env = {
        **scrub_git_location_env(BASE_ENV),
        **{
            k: _render(str(v), contexts)
            for k, v in (zone_step.get("env") or {}).items()
        },
        "GITHUB_OUTPUT": str(github_output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "classify_step_summary"),
        "PATH": f"{python_dir}:{BASE_ENV['PATH']}",
    }
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", _render(str(zone_step["run"]), contexts)],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    for line in github_output.read_text().splitlines():
        if line.startswith("docs_only="):
            return line.removeprefix("docs_only=")
    raise AssertionError("the zone step wrote no docs_only output")


def _drift(count: int) -> list[str]:
    return [f"src/drift/{LONG_NAME}_{i}.py" for i in range(count)]


def test_pr_files_are_its_own_when_the_base_has_drifted(tmp_path: Path) -> None:
    changed = _run_diff_step(
        tmp_path, pr_files=["docs/guide.md"], base_drift_files=_drift(800)
    ).listed
    assert changed == "docs/guide.md,", (
        "the step listed files the pull request did not change: "
        f"{len(changed)} characters, starting {changed[:120]!r}"
    )


def test_file_list_handed_to_the_classifier_fits_one_environment_string(
    tmp_path: Path,
) -> None:
    changed = _run_diff_step(
        tmp_path, pr_files=["docs/guide.md"], base_drift_files=_drift(800)
    ).listed
    assert len(changed) < ENV_STRING_LIMIT


def test_a_pr_with_an_oversized_own_diff_gets_the_full_matrix(tmp_path: Path) -> None:
    """An own diff past the limit travels in a file, so the classifier can still classify it.

    The list no longer travels as a step output, so ``changed_files`` is
    absent; the file named by ``changed_files_path`` holds the full list.
    """
    result = _run_diff_step(
        tmp_path,
        pr_files=_drift(800),
        base_drift_files=["src/other.py"],
    )
    changed = result.outputs.get("changed_files", "")
    assert changed == ""
    assert len(result.listed) > ENV_STRING_LIMIT
    assert _run_classify_step(tmp_path, result) == "false"


def test_a_very_long_docs_only_list_is_classified(tmp_path: Path) -> None:
    result = _run_diff_step(
        tmp_path,
        pr_files=[f"docs/{LONG_NAME}_{i}.md" for i in range(800)],
        base_drift_files=["src/other.py"],
    )
    assert len(result.listed) > ENV_STRING_LIMIT
    assert _run_classify_step(tmp_path, result) == "true"


def test_a_very_long_list_with_one_code_file_gets_the_full_matrix(
    tmp_path: Path,
) -> None:
    result = _run_diff_step(
        tmp_path,
        pr_files=[f"docs/{LONG_NAME}_{i}.md" for i in range(800)] + ["src/zz_code.py"],
        base_drift_files=["src/other.py"],
    )
    assert _run_classify_step(tmp_path, result) == "false"


def test_an_empty_list_gets_the_full_matrix(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    list_file = tmp_path / "zone-changed-files.txt"
    list_file.write_text("")
    run = DiffRun(outputs={"changed_files_path": str(list_file)}, listed="", repo=repo)
    assert _run_classify_step(tmp_path, run) == "false"


def _push_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "dev")
    before = _commit_files(repo, ["README.md"], "first commit")
    _commit_files(repo, ["src/app.py"], "add code")
    last = _commit_files(repo, ["docs/guide.md"], "add docs")
    return repo, before, last


def test_a_push_lists_every_file_of_the_pushed_range(tmp_path: Path) -> None:
    repo, before, last = _push_repo(tmp_path)
    contexts = {
        "github.event_name": "push",
        "github.event.before": before,
        "github.sha": last,
        "github.event.pull_request.base.sha": "",
        "github.event.pull_request.head.sha": "",
    }
    result = _execute_diff_step(tmp_path, repo, contexts)
    assert result.listed == "docs/guide.md,src/app.py,"
    assert _run_classify_step(tmp_path, result) == "false"


@pytest.mark.parametrize("event_name", ["merge_group", "schedule", "workflow_dispatch"])
def test_another_event_lists_nothing_and_gets_the_full_matrix(
    tmp_path: Path, event_name: str
) -> None:
    repo, _before, last = _push_repo(tmp_path)
    contexts = {
        "github.event_name": event_name,
        "github.event.before": "",
        "github.sha": last,
        "github.event.pull_request.base.sha": "",
        "github.event.pull_request.head.sha": "",
    }
    result = _execute_diff_step(tmp_path, repo, contexts)
    assert result.listed == ""
    assert _run_classify_step(tmp_path, result) == "false"
