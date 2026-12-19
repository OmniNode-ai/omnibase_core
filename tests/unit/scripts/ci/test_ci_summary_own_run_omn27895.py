# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-27895: CI Summary never counts its own run as the replacement in flight.

Recorded case: omnimarket#8199, where a cancelled earlier CI run left rows that the
gate's own, newer, running CI run held PENDING until the poller's deadline. This
repository registers ``advisory-job-gate / advisory-job-gate`` as an expected
external context, and ci.yml itself calls it, so the producer workflow of that row
is the workflow CI Summary runs in.
"""

from __future__ import annotations

from datetime import UTC, datetime

from scripts.ci.ci_summary_gate import (
    EXIT_FAILURE,
    EXIT_PENDING,
    EXPECTED_EXTERNAL_CONTEXTS,
    evaluate,
)
from tests.unit.scripts.ci.test_ci_summary_gate import (
    _HEAD_A,
    _all_good,
    _check_run,
)

NOW = datetime(2026, 10, 17, 12, tzinfo=UTC)
CALLED_CONTEXT = "advisory-job-gate / advisory-job-gate"
CANCELLED_RUN = 7
OWN_RUN = 9
OTHER_NEWER_RUN = 10
CI_WORKFLOW = 42


def _rows() -> list[dict]:
    """Every expected context green, the called one a cancelled row of run 7."""
    rows = [
        _check_run(name, "success", head_sha=_HEAD_A)
        for name in EXPECTED_EXTERNAL_CONTEXTS
        if name != CALLED_CONTEXT
    ]
    cancelled = _check_run(
        CALLED_CONTEXT,
        "cancelled",
        head_sha=_HEAD_A,
        completed_at="2026-10-16T12:00:00Z",
    )
    cancelled["details_url"] = (
        f"https://github.com/OmniNode-ai/omnibase_core/actions/runs/{CANCELLED_RUN}/job/1"
    )
    return [*rows, cancelled]


def _runs(*newer: tuple[int, str]) -> list[dict]:
    return [
        {
            "id": run_id,
            "workflow_id": CI_WORKFLOW,
            "event": "pull_request",
            "head_sha": _HEAD_A,
            "status": status,
        }
        for run_id, status in [(CANCELLED_RUN, "completed"), *newer]
    ]


def _own_jobs() -> list[dict]:
    return [{**job, "run_id": OWN_RUN} for job in _all_good()]


def test_own_run_is_never_the_replacement_in_flight() -> None:
    code, report = evaluate(
        _own_jobs(),
        external_check_runs=_rows(),
        workflow_runs=_runs((OWN_RUN, "in_progress")),
        now=NOW,
    )
    assert code == EXIT_FAILURE, report
    assert CALLED_CONTEXT in report


def test_own_run_alone_holds_nothing_even_when_it_is_the_only_newer_run() -> None:
    # Control: with no own-run provenance the same index still holds PENDING, so
    # the failure above comes from the exclusion and not from a changed fixture.
    code, report = evaluate(
        _all_good(),
        external_check_runs=_rows(),
        workflow_runs=_runs((OWN_RUN, "in_progress")),
        now=NOW,
    )
    assert code == EXIT_PENDING, report


def test_own_run_another_newer_run_still_holds_pending() -> None:
    code, report = evaluate(
        _own_jobs(),
        external_check_runs=_rows(),
        workflow_runs=_runs((OWN_RUN, "in_progress"), (OTHER_NEWER_RUN, "queued")),
        now=NOW,
    )
    assert code == EXIT_PENDING, report


def test_own_run_cancelled_context_with_no_newer_run_still_fails() -> None:
    code, report = evaluate(
        _own_jobs(),
        external_check_runs=_rows(),
        workflow_runs=_runs(),
        now=NOW,
    )
    assert code == EXIT_FAILURE, report
