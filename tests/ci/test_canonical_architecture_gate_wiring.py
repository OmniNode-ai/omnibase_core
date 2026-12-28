# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The canonical architecture ratchet runs as one check-only hook, which the hook suite job runs in CI (OMN-28642).

The hook command runs here, as committed, on a throwaway repository: a planted shared module is
refused with its file, line, rule and canonical place, and a handler its contract names is accepted.
It runs as on a lab host, whose workspace holds another omnimarket commit than the pinned one.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

from omnibase_core.validators.no_unguarded_git_subprocess import (
    scrub_git_location_env,
)

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
JOB = "precommit-suite"
FACTS = "node_canonical_architecture_facts_effect"
CHECK = "node_canonical_architecture_check_compute"
PIN = re.compile(
    r"omnimarket @ git\+https://github\.com/OmniNode-ai/omnimarket@(dev-[0-9]{14}-[0-9a-f]{12})"
)


def _hook() -> dict[str, object]:
    config = yaml.safe_load(
        (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    )
    (hook,) = [
        hook
        for repo in config["repos"]
        for hook in repo["hooks"]
        if str(hook["id"]).startswith("canonical-architecture-")
    ]
    return hook


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=canary", "-c", "user.email=canary@example.com", *args],
        cwd=repo,
        env=scrub_git_location_env(),
        capture_output=True,
        check=True,
    )


def _judge(tmp_path: Path, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "dev")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/dev", "HEAD")
    for name, text in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    workspace = tmp_path / "workspace"
    (workspace / "omnimarket").mkdir(parents=True)
    _git(workspace / "omnimarket", "init", "-q", "-b", "dev")
    _git(workspace / "omnimarket", "commit", "-q", "--allow-empty", "-m", "another")
    return subprocess.run(
        shlex.split(str(_hook()["entry"])),
        cwd=repo,
        env={**scrub_git_location_env(), "OMNIBASE_PATH": str(workspace)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_hook_suite_job_runs_the_hook_against_the_merge_base() -> None:
    jobs = yaml.safe_load(
        (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )["jobs"]
    job = jobs[JOB]
    assert "if" not in job
    (suite,) = [
        s for s in job["steps"] if "pre-commit run --all-files" in s.get("run", "")
    ]
    assert "continue-on-error" not in suite
    checkout = next(s for s in job["steps"] if "checkout" in s.get("uses", ""))
    assert checkout["with"]["fetch-depth"] == 0
    skipped = (ROOT / ".github/precommit-suite-skip.yaml").read_text(encoding="utf-8")
    assert "canonical-architecture" not in skipped
    assert len(set(PIN.findall(str(_hook()["entry"])))) == 1


def test_the_hook_pins_a_dev_merge_tag_never_a_commit() -> None:
    """A commit pin of a sibling repository is refused (OMN-18594)."""
    entry = str(_hook()["entry"])
    refs = re.findall(r"omnimarket(?:\.git)?@([^\"' ]+)", entry)
    assert len(refs) == 2
    assert [r for r in refs if not re.fullmatch(r"dev-[0-9]{14}-[0-9a-f]{12}", r)] == []


def test_one_hook_to_read_first_and_only_check() -> None:
    """One hook: a runner that starts hooks side by side would judge a facts file not yet written."""
    hook = _hook()
    entry = str(hook["entry"])
    assert entry.index(f" node {FACTS} ") < entry.index(f" node {CHECK} ")
    assert f'{FACTS} "$@" && ' in entry
    assert "|| true" not in entry
    assert hook["stages"] == ["pre-commit"]
    assert hook["pass_filenames"] is False


def test_a_planted_shared_module_is_refused(tmp_path: Path) -> None:
    done = _judge(
        tmp_path, {"src/pkg/utils/pick.py": "def pick(rows):\n    return rows[:3]\n"}
    )
    assert done.returncode == 1
    assert "src/pkg/utils/pick.py:1: [logic-outside-nodes] pick " in done.stderr
    assert "src/pkg/nodes/node_<name>/handlers/handler_<name>.py" in done.stderr


def test_a_handler_its_contract_names_is_accepted(tmp_path: Path) -> None:
    node = "src/pkg/nodes/node_pick_compute"
    done = _judge(
        tmp_path,
        {
            f"{node}/contract.yaml": "handler:\n  class: HandlerPick\n",
            f"{node}/handlers/handler_pick.py": "class HandlerPick:\n    def handle(self, rows):\n        return rows[:3]\n",
        },
    )
    assert done.returncode == 0, done.stderr
