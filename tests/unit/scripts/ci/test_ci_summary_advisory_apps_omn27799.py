# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""CI Summary treats every check a listed GitHub App writes as advisory (OMN-27799).

A trial partner's App writes check-runs on this repository: a skipped run, neutral
results and per-tag names. The match is the App's identity (``app.slug`` on the
check-runs row), read from the ``advisory_apps`` key of
``scripts/ci/ci_summary_sweep_exclusions.json``, never from check names and never
from code. The poller step of ``ci.yml`` drops a listed App's rows before the gate
reads them (the gate script's code size is a shrink-only ratchet) and reports them.

The tests run the step's own jq programs (the ``ADVISORY_APPS_JQ`` and
``ADVISORY_ROWS_JQ`` env of the poller) over fixture check-runs responses, then give
the kept rows to ``ci_summary_gate.evaluate``: a failing check from a listed App
passes, the same check from an unlisted App fails, and an own failing check fails.

Ticket: OMN-27799
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts.ci import ci_summary_gate as gate
from scripts.ci.ci_summary_gate import EXIT_FAILURE, EXIT_SUCCESS

from .test_ci_summary_gate import _ALL_EXTERNAL_GREEN, _all_good, _check_run

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed"),
]

REPO_ROOT = Path(__file__).resolve().parents[4]
NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
LISTED = "partner-app"
UNLISTED = "other-app"


def _env() -> dict[str, str]:
    wf = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text())
    for job in wf["jobs"].values():
        for step in job.get("steps", []):
            if str(step.get("name", "")).startswith("Poll run jobs and compute"):
                return step["env"]
    raise AssertionError("poll step not found")


def _jq(program: str, payload: Any, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["jq", "-c", *args, program],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def _apps(registry: Any) -> subprocess.CompletedProcess[str]:
    return _jq(_env()["ADVISORY_APPS_JQ"], registry)


def _split(rows: list[dict], apps: list[str]) -> tuple[list[dict], list[dict]]:
    """Return (kept, advisory) rows exactly as the poller step splits them."""
    program = _env()["ADVISORY_ROWS_JQ"]
    out = []
    for listed in ("false", "true"):
        done = _jq(
            program, rows, "--argjson", "adv", json.dumps(apps), "--argjson",
            "listed", listed,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        out.append(json.loads(done.stdout))
    return out[0], out[1]


def _row(
    name: str,
    conclusion: str | None,
    *,
    app: str | None,
    status: str = "completed",
) -> dict:
    row = _check_run(
        name,
        conclusion,
        status=status,
        started_at="2026-12-18T11:00:00Z",
        completed_at="2026-12-18T11:01:00Z" if status == "completed" else None,
    )
    if app is not None:
        row["app"] = {"slug": app, "name": "An App"}
    return row


def _verdict(*rows: dict, apps: tuple[str, ...] = (LISTED,)) -> tuple[int, str]:
    kept, _ = _split([*_ALL_EXTERNAL_GREEN, *rows], list(apps))
    return gate.evaluate(_all_good(), external_check_runs=kept, now=NOW)


@pytest.mark.parametrize(
    "conclusion", ["failure", "neutral", "skipped", "cancelled", "timed_out"]
)
def test_a_listed_apps_check_never_fails_whatever_its_conclusion(
    conclusion: str,
) -> None:
    code, report = _verdict(_row("per-tag check v1.2.3", conclusion, app=LISTED))
    assert code == EXIT_SUCCESS, report


def test_a_listed_apps_running_check_does_not_hold_the_gate_pending() -> None:
    code, report = _verdict(_row("slow check", None, app=LISTED, status="in_progress"))
    assert code == EXIT_SUCCESS, report


def test_a_listed_app_is_matched_by_identity_not_by_check_name() -> None:
    rows = [_row(f"tag-{n}", "failure", app=LISTED) for n in range(3)]
    code, report = _verdict(*rows)
    assert code == EXIT_SUCCESS, report


def test_the_split_reports_exactly_the_listed_apps_rows() -> None:
    rows = [
        _row("a", "failure", app=LISTED),
        _row("b", "failure", app=UNLISTED),
        _row("c", "failure", app=None),
    ]
    kept, advisory = _split(rows, [LISTED])
    assert [r["name"] for r in advisory] == ["a"]
    assert [r["name"] for r in kept] == ["b", "c"]


def test_the_slug_is_matched_case_insensitively_and_trimmed() -> None:
    kept, advisory = _split([_row("a", "failure", app=" Partner-App ")], [LISTED])
    assert kept == [] and len(advisory) == 1


def test_control_the_same_check_from_an_unlisted_app_fails() -> None:
    code, report = _verdict(_row("per-tag check v1.2.3", "failure", app=UNLISTED))
    assert code == EXIT_FAILURE, report
    assert "per-tag check v1.2.3 (failure)" in report


def test_control_a_check_with_no_app_identity_fails() -> None:
    code, report = _verdict(_row("anonymous check", "failure", app=None))
    assert code == EXIT_FAILURE, report


def test_control_an_empty_list_admits_nothing() -> None:
    code, report = _verdict(_row("per-tag check", "failure", app=LISTED), apps=())
    assert code == EXIT_FAILURE, report


def test_control_an_own_failing_check_still_fails_beside_a_listed_app() -> None:
    code, report = _verdict(
        _row("per-tag check", "failure", app=LISTED),
        _row("Some Own Gate", "failure", app="github-actions"),
    )
    assert code == EXIT_FAILURE, report
    assert "Some Own Gate (failure)" in report


def test_control_a_failing_job_of_this_run_still_fails() -> None:
    jobs = _all_good()
    jobs[0] = {**jobs[0], "conclusion": "failure"}
    kept, _ = _split(
        [*_ALL_EXTERNAL_GREEN, _row("per-tag check", "success", app=LISTED)], [LISTED]
    )
    code, report = gate.evaluate(jobs, external_check_runs=kept, now=NOW)
    assert code == EXIT_FAILURE, report


def test_control_a_listed_app_cannot_hide_a_same_named_own_failure() -> None:
    code, report = _verdict(
        _row("Shared Name", "failure", app="github-actions"),
        _row("Shared Name", "success", app=LISTED),
    )
    assert code == EXIT_FAILURE, report


def test_control_a_listed_app_cannot_stand_in_for_a_required_context() -> None:
    name = gate.EXPECTED_EXTERNAL_CONTEXTS[0]
    rows = [r for r in _ALL_EXTERNAL_GREEN if r["name"] != name]
    kept, _ = _split([*rows, _row(name, "success", app=LISTED)], [LISTED])
    code, _report = gate.evaluate(_all_good(), external_check_runs=kept, now=NOW)
    assert code != EXIT_SUCCESS


def test_the_list_is_read_normalised_from_the_registry() -> None:
    done = _apps({"advisory_apps": [" Partner-App "], "a check": {"reason": "r"}})
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [LISTED]


def test_an_absent_key_is_an_empty_list() -> None:
    done = _apps({})
    assert done.returncode == 0 and json.loads(done.stdout) == []


@pytest.mark.parametrize(
    "bad",
    [
        "partner-app",
        [""],
        ["  "],
        [3],
        ["github-actions"],
        ["GitHub-Actions "],
        {"a": 1},
    ],
)
def test_a_malformed_list_refuses_the_step(bad: object) -> None:
    assert _apps({"advisory_apps": bad}).returncode != 0


def test_the_shipped_registry_is_well_formed_and_the_gate_still_loads_it() -> None:
    path = REPO_ROOT / "scripts/ci/ci_summary_sweep_exclusions.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    done = _apps(registry)
    assert done.returncode == 0, done.stderr
    assert isinstance(registry["advisory_apps"], list)
    assert "advisory_apps" not in gate.EXTERNAL_SWEEP_EXCLUSIONS
    assert gate.validate_sweep_exclusions(gate.EXTERNAL_SWEEP_EXCLUSIONS) == []


def test_the_poller_reads_the_filtered_file_and_fails_closed() -> None:
    wf = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text())
    script = next(
        s["run"]
        for j in wf["jobs"].values()
        for s in j.get("steps", [])
        if str(s.get("name", "")).startswith("Poll run jobs and compute")
    )
    filtered = script.index("ADVISORY_ROWS_JQ")
    assert filtered < script.index("ci_summary_gate.py --jobs-file")
    assert "ADVISORY_APPS_JQ" in script and "exit 1" in script[:filtered]


def _shipped_apps() -> list[str]:
    path = REPO_ROOT / "scripts/ci/ci_summary_sweep_exclusions.json"
    done = _apps(json.loads(path.read_text(encoding="utf-8")))
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("conclusion", ["neutral", "skipped", "failure"])
def test_the_shipped_overlay_makes_latchkey_app_checks_advisory(
    conclusion: str,
) -> None:
    apps = _shipped_apps()
    assert "latchkey-app" in apps
    rows = [_row(f"tag v{n}", conclusion, app="latchkey-app") for n in range(2)]
    kept, advisory = _split([*_ALL_EXTERNAL_GREEN, *rows], apps)
    assert len(advisory) == 2
    code, report = gate.evaluate(_all_good(), external_check_runs=kept, now=NOW)
    assert code == EXIT_SUCCESS, report


def test_the_shipped_overlay_still_fails_a_non_latchkey_external_check() -> None:
    apps = _shipped_apps()
    kept, _ = _split(
        [*_ALL_EXTERNAL_GREEN, _row("tag v1", "failure", app="other-app")], apps
    )
    code, report = gate.evaluate(_all_good(), external_check_runs=kept, now=NOW)
    assert code == EXIT_FAILURE, report


def test_the_poller_log_names_the_advisory_rows() -> None:
    wf = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text())
    script = next(
        s["run"]
        for j in wf["jobs"].values()
        for s in j.get("steps", [])
        if str(s.get("name", "")).startswith("Poll run jobs and compute")
    )
    assert "advisory App check, reported and not judged" in script


def test_no_workflow_file_carries_the_app_identity() -> None:
    hits = [
        p.name
        for p in (REPO_ROOT / ".github/workflows").glob("*.y*ml")
        if "latchkey" in p.read_text(encoding="utf-8").lower()
    ]
    assert hits == []
