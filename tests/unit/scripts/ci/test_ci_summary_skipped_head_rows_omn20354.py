# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-20354: a skipped row on the branch head, and an exclusion about to expire.

On 2026-12-24 dev went red on one row: ``shadow-metrics-harvest.yml`` runs on
``workflow_run``, so its check-runs land on the default branch head, and its job
carried an ``if:`` that was false for every CI run not started by a pull request.
The sweep exclusion that admitted the skipped row had expired on 2026-12-20, with
no warning before that day.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts.ci import ci_summary_gate as gate
from tests.ci.test_draft_runs_nothing_omn26815 import DRAFT_IF

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
HARVEST = WORKFLOWS / "shadow-metrics-harvest.yml"

#: Triggers whose runs carry the default branch's head sha, so every row they
#: post, a skipped one included, is on that head.
DEFAULT_HEAD_EVENTS = frozenset(
    {
        "branch_protection_rule",
        "check_run",
        "check_suite",
        "discussion",
        "discussion_comment",
        "gollum",
        "issue_comment",
        "issues",
        "label",
        "milestone",
        "status",
        "workflow_run",
    }
)
#: The day dev was found red. Fixed, so the reading does not change with the
#: clock; an entry's own expiry is announced by CI Summary's warning instead.
OBSERVED = datetime(2026, 12, 24, 12, tzinfo=UTC)


def _load(path: Path) -> dict[Any, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _triggers(workflow: dict[Any, Any]) -> set[str]:
    # PyYAML reads the bare key ``on`` as the boolean True.
    on = workflow.get("on", workflow.get(True))
    return {on} if isinstance(on, str) else set(on or ())


def _skippable_jobs(jobs: dict[str, Any]) -> set[str]:
    """Job keys GitHub can conclude ``skipped``: a condition, or a skippable need."""

    skippable: set[str] = set()
    while True:
        found = set()
        for key, job in jobs.items():
            condition = str(job.get("if", "")).strip()
            needs = job.get("needs", [])
            needs = [needs] if isinstance(needs, str) else needs
            # OMN-28303: the draft rule is true where there is no pull request,
            # which is every event that lands a row on the branch head.
            if condition in {"always()", "${{ always() }}", DRAFT_IF}:
                continue
            if condition or skippable.intersection(needs):
                found.add(key)
        if found == skippable:
            return skippable
        skippable = found


def test_no_skipped_row_lands_on_the_branch_head_and_is_counted() -> None:
    active, _expired = gate.active_sweep_exclusions(
        gate.EXTERNAL_SWEEP_EXCLUSIONS, now=OBSERVED
    )
    scanned: set[str] = set()
    counted: list[str] = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        workflow = _load(path)
        if not _triggers(workflow) & DEFAULT_HEAD_EVENTS:
            continue
        scanned.add(path.name)
        jobs = workflow["jobs"]
        for key in sorted(_skippable_jobs(jobs)):
            name = str(jobs[key].get("name") or key)
            if name not in active:
                counted.append(f"{path.name}: {name}")
    assert HARVEST.name in scanned, "the scan read no workflow_run workflow"
    assert counted == [], (
        "these jobs can leave a skipped row on the default branch head that CI "
        "Summary counts; move the condition from the job to its steps"
    )


def test_no_skipped_row_from_the_harvest_job_and_it_still_harvests_only_prs() -> None:
    job = _load(HARVEST)["jobs"]["harvest"]
    assert "if" not in job
    assert job["env"]["HARVEST"] == (
        "${{ github.event_name == 'workflow_dispatch' "
        "|| github.event.workflow_run.event == 'pull_request' }}"
    )
    idle = [s for s in job["steps"] if s.get("if") == "env.HARVEST != 'true'"]
    assert len(idle) == 1
    assert "nothing to harvest" in idle[0]["run"]
    working = [s for s in job["steps"] if s is not idle[0]]
    assert working
    for step in working:
        assert str(step.get("if", "")).startswith("env.HARVEST == 'true'"), step["name"]


def _summary_step() -> dict[str, Any]:
    steps = _load(WORKFLOWS / "ci.yml")["jobs"]["ci-summary"]["steps"]
    return next(
        s
        for s in steps
        if s.get("name") == "Poll run jobs and compute fail-closed CI Summary verdict"
    )


def _warn(tmp_path: Path, expires_in_days: int) -> subprocess.CompletedProcess[str]:
    """Run the poller step's own expiry-warning lines against a fixture registry."""

    step = _summary_step()
    script = step["run"]
    begin = script.index("# EXPIRY_WARNING_BEGIN")
    end = script.index("# EXPIRY_WARNING_END")
    expires = datetime.now(UTC).date() + timedelta(days=expires_in_days)
    registry = tmp_path / "scripts" / "ci" / "ci_summary_sweep_exclusions.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(
        json.dumps(
            {
                "Some Job": {
                    "reason": "Owned exception",
                    "ticket": "OMN-20354",
                    "added": (expires - timedelta(days=60)).isoformat(),
                    "expires": expires.isoformat(),
                },
                "advisory_apps": ["latchkey-app"],
            }
        ),
        encoding="utf-8",
    )
    jq = shutil.which("jq")
    assert jq, "jq is what the poller step runs"
    env = {
        "PATH": f"{Path(jq).parent}:/usr/bin:/bin",
        "EXPIRY_WARNING_DAYS": step["env"]["EXPIRY_WARNING_DAYS"],
        "EXPIRING_EXCLUSIONS_JQ": step["env"]["EXPIRING_EXCLUSIONS_JQ"],
    }
    return subprocess.run(
        ["bash", "-c", f"set -uo pipefail\n{script[begin:end]}"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


@pytest.mark.parametrize("days", [1, 7, 14])
def test_an_expiring_entry_is_a_warning_before_it_expires(
    tmp_path: Path, days: int
) -> None:
    done = _warn(tmp_path, days)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) == 1, done.stdout + done.stderr
    assert lines[0].startswith("::warning::CI Summary sweep exclusion Some Job")
    assert "(OMN-20354)" in lines[0]
    assert f"in {days} day(s)" in lines[0]


@pytest.mark.parametrize("days", [-1, 0, 15])
def test_a_spent_or_distant_entry_is_not_reported_as_expiring(
    tmp_path: Path, days: int
) -> None:
    done = _warn(tmp_path, days)
    assert done.returncode == 0, done.stderr
    assert done.stdout == ""


def test_the_expiring_warning_runs_before_the_poll_and_at_least_a_week_ahead() -> None:
    step = _summary_step()
    assert int(step["env"]["EXPIRY_WARNING_DAYS"]) >= 7
    script = step["run"]
    assert script.index("# EXPIRY_WARNING_END") < script.index("while true; do")
