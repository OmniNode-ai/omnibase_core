# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Fail-closed verdict for the ``CI Summary`` required-context poller (OMN-14127).

Why this exists
---------------
``CI Summary`` is a required branch-protection context on omnibase_core's ``dev``
and ``main`` branches. It used to be a ``needs``-gated aggregator job
(``needs: [quality-gate, tests-gate, boundary-validation]``,
all self-hosted leaves). A ``needs``-gated job gets **no** GitHub check-run until
its ``needs`` reach a terminal state, so under self-hosted runner-fleet
saturation the gate jobs never terminalized and ``CI Summary`` was **absent** —
the PR wedged ``BLOCKED`` forever with no auto-recovery. This is structurally
identical to the omniclaude wedge fixed in omniclaude #1870, ported here.

The ``ci-summary`` workflow job is now a NO-``needs``, GitHub-hosted poller: its
check-run instantiates immediately (so the required context can never be
absent), and it calls this module in a loop against the current run's job list
until a terminal verdict is reached (or a bounded deadline fires → fail-closed).

Verdict policy — DEFAULT-DENY, FAIL-CLOSED
------------------------------------------
Two independent checks; both must be satisfied for success:

1. **Default-deny failure sweep.** Any job in the run that is *present*,
   *completed*, and whose conclusion is not ``success``/``skipped`` fails the
   gate — UNLESS it is the poller itself or one of a small, explicit
   :data:`SOFT_ALLOWLIST` of jobs that already exist in ``ci.yml`` as
   non-gating (advisory / orphan). Non-exempt running rows hold the verdict at
   PENDING and are re-polled. This can only ever be *stricter* than the old
   mechanism, never a rubber-stamp.

2. **Completeness anchor.** Success additionally requires that every
   :data:`GATE_JOBS` aggregate gate is *present and completed* with a
   ``success``/``skipped`` conclusion. ``quality-gate`` and ``tests-gate`` are
   themselves ``if: always()`` fail-closed aggregators over all substantive leaf
   jobs, so requiring them present+good proves the whole substantive matrix
   actually ran and passed. ``boundary-validation`` (Cross-repo boundary
   validation) remains a required leaf alongside the aggregate gates. This
   prevents a *false green* before late-created jobs (``detect-changes`` →
   ``test-parallel`` → ``*-gate``) have even been instantiated: a pure "all
   currently-present jobs passed" check would go green too early.

If a gate is missing or still running, the verdict is PENDING (poll again). At
the caller's deadline, PENDING is converted to FAILURE (fail-closed): the
required context always reaches a terminal state.

Exit codes: ``0`` success, ``1`` failure, ``2`` pending.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

# The poller's own job — excluded to avoid self-deadlock.
SELF_JOB_NAME = "CI Summary"

# Tables the gate reads as data (the baselined gate file only shrinks).
_TABLES = json.loads(
    Path(__file__).with_name("ci_summary_gate_tables.json").read_text(encoding="utf-8")
)

# Aggregate gate jobs that must all be present + completed + good for success.
# These retain the repo-owned gates from the old needs-based ``ci-summary``
# (``needs: [quality-gate, tests-gate, boundary-validation]``);
# ``quality-gate`` and ``tests-gate`` are ``if: always()`` fail-closed aggregators
# over their leaf jobs. Names are the ``name:`` fields from ci.yml (NOT the job
# keys) because the GitHub jobs API reports the display name.
# OMN-18031: the per-run runner routing decision (ci.yml `route`, a `uses:`
# job, so the jobs API reports it as "<caller display name> / <inner job
# name>"). THIS LINE IS HALF THE MECHANISM: the default-deny sweep below
# already fails when a present job FAILS, but an unregistered job that is `skipped`
# or ABSENT yields SUCCESS. Without this entry, deleting `route` from
# ci.yml would silently retire per-run routing on a fully green run — and
# because routing is deliberately INERT while this repo's trusted seam
# reads '["ubuntu-latest"]', nothing about job PLACEMENT would change to
# reveal it. That is the exact silent-retirement shape this tuple exists
# for, and it is worse here than elsewhere: the only observable difference
# between "routing works and chose hosted" and "routing is gone" is a
# decision artifact nobody is required to read. The job is unconditional in
# ci.yml (no `needs:`, no `if:`), so a skip is anomalous and never a
# legitimate opt-out — hence the paired STRICT_SUCCESS_JOBS entry below.
# Renaming either half of the name string breaks this registration.
# OMN-18790: the skip-count baseline ratchet (epic OMN-18775, ported from
# omnibase_infra's OMN-18776). THIS LINE IS HALF THE MECHANISM, on the
# identical reasoning as routing above: the default-deny sweep below
# already fails CI Summary when a present job FAILS, but an unregistered job
# that is `skipped` or ABSENT yields SUCCESS. The failure mode it closes is
# itself silent and measured -- this repo's integration matrix skipped the
# same 17 tests and its unit matrix the same 60, byte-identical id sets
# across five consecutive runs on 2026-09-18 -- so a gate that could be
# silently deleted would reproduce the exact shape it exists to refuse. The
# job is unconditional in ci.yml (`if: always()`), so a skip is anomalous
# and never a legitimate opt-out -- hence the paired STRICT_SUCCESS_JOBS
# entry below. It is deliberately NOT a raw branch-protection context:
# adding one would block every in-flight PR whose run predates the job, and
# this registration is enforcement-equivalent. Renaming the string breaks
# the registration. Pinned by tests/ci/test_skip_count_ratchet_omn18790.py.
# OMN-18865: the pre-merge wheel content-parity gate (ci.yml
# `wheel-content-parity`). It is an ORDINARY job running a pinned
# composite action, NOT a `uses:` job, so the jobs API reports its own
# display name as a SINGLE segment -- unlike the `route` entry above,
# which is a reusable and therefore reads as "<caller> / <inner job>".
#
# THE STRING MUST BE THE CHECK-RUN NAME, and this repository's own suite
# cannot tell you when it is not. The tests here compare this tuple
# against ci.yml and against the committed snapshot; neither knows what
# GitHub will actually name the run. A stale " / wheel-content-parity"
# suffix survived here from an earlier reusable-workflow design of this
# same gate and passed all 64 tests. It was caught only by reading the
# live check-run name off an open pull request, which is the one thing
# that can catch it, and had it merged the poller would have waited for a
# context nothing mints and wedged `dev` at the deadline. Verify against a
# live run before changing this string.
#
# Registered on the identical reasoning as the `route` entry above: the
# default-deny sweep already fails when a present job FAILS, but an
# unregistered job that is `skipped` or ABSENT yields SUCCESS -- so
# without this entry, deleting it from ci.yml would silently retire the
# proof on a fully green run.
# OMN-20074: the verification gates folded into ci.yml out of standalone
# workflows that were reachable only through their embedded occ-preflight.
# Registered on the identical reasoning as the entries above: the
# default-deny sweep fails when one FAILS, but an unregistered job that is
# `skipped` or ABSENT yields SUCCESS, so without this line deleting a fold
# from ci.yml would read as a green run. It is unconditional in ci.yml
# (no `if:`, no `needs:`), hence the paired STRICT_SUCCESS_JOBS entry.
# The dry-run is an ordinary job reported by its own name, and its path
# filter runs in its steps so the job itself always reports.
# `handshake-policy-gate` (merge_group only, skipped on every
# pull_request run) is deliberately NOT here: a skipped `uses:` caller posts
# no job under its composed name, so an anchor would hold every pull request
# PENDING. The default-deny sweep covers its failure.
# Pinned by tests/ci/test_ci_fold_gates_omn20074.py.
# GATE_JOBS entries are data in ci_summary_gate_tables.json.
GATE_JOBS: tuple[str, ...] = tuple(_TABLES["gate_jobs"])

# Following the OMN-14350 STRICT_SUCCESS_JOBS precedent: jobs must be EXACTLY
# ``success`` — stricter than GATE_JOBS membership, whose completeness anchor
# accepts ``success``||``skipped``. Each of these runs UNCONDITIONALLY in ci.yml
# (no ``if:``, no ``needs:``), so a SKIPPED or CANCELLED conclusion is anomalous
# un-enforcement and must fail closed, not pass.
# OMN-18865: paired with the GATE_JOBS entry above, same reasoning --
# GATE_JOBS' completeness anchor accepts ``skipped`` as complete, so
# this is the half that makes a SKIPPED (or CANCELLED) parity job fail
# closed rather than pass. The job carries no `if:` and no `needs:`,
# so it always runs to a terminal conclusion and a `skipped` here is a
# failure-to-run, never a legitimate absence.
# OMN-18031: paired with the GATE_JOBS entry above. GATE_JOBS' anchor
# accepts ``skipped`` as complete, so this is the half that makes a
# SKIPPED (or CANCELLED) route job fail closed rather than pass.
# OMN-18790: paired with the GATE_JOBS entry above, same reasoning --
# GATE_JOBS' completeness anchor accepts ``skipped`` as complete, so
# this is the half that makes a SKIPPED (or CANCELLED) ratchet job fail
# closed rather than pass. The job is `if: always()` in ci.yml and
# decides internally whether there is a run to ratchet, so it reaches
# `success` even on a docs-only diff; a `skipped` conclusion means the
# job was removed or wedged, never that the check legitimately opted
# out.
# OMN-20074: paired with the GATE_JOBS entry above, same reasoning --
# GATE_JOBS' anchor accepts ``skipped`` as complete, so this is the half
# that makes a SKIPPED (or CANCELLED) fold fail closed. The job has
# no `if:` or `needs:`, so a skip is a failure-to-run, never an opt-out.
# STRICT_SUCCESS_JOBS entries are data in ci_summary_gate_tables.json.
STRICT_SUCCESS_JOBS: frozenset[str] = frozenset(_TABLES["strict_success_jobs"])

# Jobs that do NOT gate merge today (verified against ci.yml ``needs`` graph on
# 2026-07-07). The default-deny sweep ignores these so it never newly-wedges a
# PR on a job that is already non-blocking. Keep this list SMALL and only add
# jobs that genuinely already exist in ci.yml as non-gating:
#   - "Contract Compliance" (compliance): an ORPHAN job — not in any ``needs:``
#     and not a required branch-protection context.
#   - "Shadow Selection Compare" (shadow-compare): deliberately report-only.
#     It compares a counterfactual test selection with the authoritative full
#     suite and uploads the record; it defines no pass/fail policy and carries
#     ``continue-on-error: true``. Treating it as required through the default-
#     deny sweep would manufacture a gate from a telemetry-only surface.
SOFT_ALLOWLIST: frozenset[str] = frozenset(
    {
        "Contract Compliance",  # compliance: orphan job, not gated, not required
        "Shadow Selection Compare",  # shadow-compare: report-only telemetry
    }
)

# L4: EXPECTED_EXTERNAL_CONTEXTS (enforce-everything gate audit, four-layer
# doctrine). Every job so far (GATE_JOBS / STRICT_SUCCESS_JOBS /
# SPEC_REQUIRED_VALIDATOR_JOBS / SOFT_ALLOWLIST) lives INSIDE ci.yml's own
# workflow run and is visible to the poller via
# ``actions/runs/{run_id}/jobs``. Two validators live in SEPARATE workflow
# files and were therefore structurally invisible to this gate before this
# entry existed — a red run of either could never turn "CI Summary" red:
#
#   - "DB ownership CI twin (B1)"        -> .github/workflows/check-db-ownership.yml
#   - "LLM refs drift check (OMN-11932)" -> .github/workflows/check-llm-refs-drift.yml
#     (removed by OMN-19391 together with the generated constants it checked:
#     with no generator and no generated file there is nothing left to drift)
#
# Both workflow files previously gated their `pull_request` trigger behind an
# `on.pull_request.paths:` filter, so before asserting them here their
# triggers were converted to always-fire + an in-job short-circuit (the
# omnibase_infra dispatch-parity-gate/deploy-gate pattern) — a job that is
# asserted must ALWAYS produce a check-run, never silently omit one because
# the touched paths didn't match.
#
# These are resolved against ``commits/{sha}/check-runs`` (NOT the in-run
# jobs endpoint — a different workflow file is a different Actions run) and
# are STRICT: present + completed + conclusion == 'success' only. Unlike
# GATE_JOBS, 'skipped' is NOT accepted here — after the always-fire
# conversion, a GitHub-level skip on one of these two check-runs would itself
# be anomalous un-enforcement (the in-job short-circuit means a
# no-relevant-changes PR still completes with a 'success' conclusion, never a
# workflow-level 'skipped').
EXPECTED_EXTERNAL_CONTEXTS: tuple[str, ...] = (
    "DB ownership CI twin (B1)",
    # OMN-18796 (epic OMN-18775): the no-new-advisory-job gate, called from
    # the ci.yml `advisory-job-gate` job against the omniclaude reusable
    # pinned by commit. Registered HERE rather than in live branch protection
    # because this repository's own committed snapshot records that no agent
    # may mutate required_status_checks
    # (tests/unit/scripts/ci/fixtures/required_status_checks_snapshot.json,
    # `_meta.note`); L4 is a first-class enforcement surface under the required
    # "CI Summary" umbrella and carries the same merge-blocking force without a
    # live branch-protection write. The caller carries no `paths:` and no
    # `branches:` filter, so it reports on every pull-request shape and cannot
    # be legitimately absent -- the admission condition this tuple requires.
    "advisory-job-gate / advisory-job-gate",
    # OMN-20074 (OCC retirement S6 part 1): the repo-owned evidence verdict,
    # from .github/workflows/call-repo-evidence-gate.yml through this
    # repository's receipt-gate reusable. Registered so ABSENCE fails like a
    # red verdict. The producer runs on pull_request, so it applies to
    # pull_request CI Summary runs only. At the original cut-over, merged dev
    # heads #1919, #1921, #1922, #1925, #1926 and #1927 carried green runs.
    "repo-evidence / dod-verify",
)

# The L4 producers do not share an event contract. The CI Summary poller runs
# on more event shapes than any individual producer, so treating the union as
# required for every event turns a producer that cannot fire into a permanent
# pending verdict. These maps state the live producer contracts explicitly.
#
# `merge_group` and `schedule` deliberately have no external contexts: none of
# the producer workflows fires on either event today. The repo-evidence
# producer fires only on pull_request. The applicability map is tested against
# the producer workflows, and `external_contexts_for_event` rejects unknown events.
_DB_OWNERSHIP_EXTERNAL_CONTEXTS: tuple[str, ...] = EXPECTED_EXTERNAL_CONTEXTS[:1]
EXTERNAL_CONTEXTS_BY_EVENT: dict[str, tuple[str, ...]] = {
    "pull_request": EXPECTED_EXTERNAL_CONTEXTS,
    "push": _DB_OWNERSHIP_EXTERNAL_CONTEXTS,
    "merge_group": (),
    "workflow_dispatch": _DB_OWNERSHIP_EXTERNAL_CONTEXTS,
    "schedule": (),
}


def external_contexts_for_event(event_name: str) -> tuple[str, ...]:
    """Return the L4 contexts whose producer actually fires for ``event_name``.

    The caller passes GitHub's event name explicitly. Missing or unknown events
    fail closed rather than defaulting to an empty applicability set, which
    would turn a poller wiring regression into a green verdict.
    """

    try:
        return EXTERNAL_CONTEXTS_BY_EVENT[event_name]
    except KeyError as error:
        raise ValueError(
            f"unsupported CI event for L4 contexts: {event_name!r}"
        ) from error


# Spec-required validator covering jobs (OMN-14127 load-bearing property).
#
# These are the ci.yml jobs the operator-locked rollup-coverage spec
# (architecture-handshakes/validator-requirements.yaml →
# model_b_rollup_enforcement.repos.omnibase_core.validator_jobs) maps every
# spec-required validator onto, resolved from job KEY to job NAME. Each runs
# UNCONDITIONALLY in ci.yml (no `if:`, no `needs:` — verified 2026-07-07), so on
# any triggered event it always runs to a terminal success/failure and NEVER
# legitimately skips.
#
# Therefore the completeness anchor requires each of these PRESENT + completed +
# strictly SUCCESS. A SKIPPED (or absent) spec-required validator is a gate
# FAILURE, not a pass: a silent path-filter/skip that drops a required validator
# out of gating must NOT green the required context. This is a DIRECT,
# defense-in-depth check — it does not delegate to the aggregate Quality Gate's
# own strict `== success` aggregation to catch a dropped leaf.
#
# `tests/unit/scripts/ci/test_ci_summary_gate.py::test_spec_validators_match_spec`
# pins this tuple to the spec (validator_jobs covering job NAMES), so a NEW
# spec-required validator cannot silently escape this anchor: adding it to the
# spec forces adding its covering job here, or CI fails.
# Notes that sat inside the tables now read from ci_summary_gate_tables.json:
# `tests/unit/scripts/ci/test_ci_summary_gate.py::test_spec_required_validator_jobs_match_spec`
SPEC_REQUIRED_VALIDATOR_JOBS: tuple[str, ...] = tuple(_TABLES["spec_validators"])

# Conclusions that count as "provably passed".
GOOD_CONCLUSIONS: frozenset[str] = frozenset({"success", "skipped"})

# OMN-18355 -- how long a `cancelled` L4 external context is treated as
# "awaiting its replacement" rather than as this head's answer.
#
# A cancellation is not a verdict. The producer was stopped before it could
# decide, and in the measured shape it was stopped BY the thing that is about
# to re-run it: a PR-body PATCH fires a second `pull_request` run of a workflow
# whose `types:` include `edited`, GitHub cancels the in-flight first run under
# the same concurrency group, and the replacement posts its own check-run
# seconds later. Reading that cancellation as a failure records a terminal
# verdict on a row that exists only because a newer run of the same producer
# took its place.
#
# 10 minutes is deliberately SHORTER than the window below: a cancellation's
# replacement is already running when the cancellation is written, whereas a
# companion-race red waits on a separate automation cycle.
CANCELLED_SUPERSESSION_GRACE_S: int = 600

# OMN-17864 -- how long a `failure` or `skipped` L4 external context is treated
# as "a verdict a re-run is about to replace" rather than as this head's answer.
#
# MECHANISM, measured on omnibase_infra#3779 and replayed in that repository's
# tests/fixtures/omn17864/: on a ticketed PR the change-control evidence
# companion is minted by AUTOMATION after the PR opens. Until it lands the PR
# body carries no evidence-source stamp and the Receipt Gate (`verify / verify`)
# is legitimately red. When the companion merges, automation PATCHes the PR
# body; every workflow whose `types:` include `edited` re-fires; the Receipt
# Gate re-runs and goes green ON ITS OWN. `CI Summary` polled inside that
# window, recorded FAILURE on a row that had completed 47 seconds earlier, and
# exited. The replacement row concluded `success` three minutes later. Only a
# human rerun cleared it, and that rerun passed with NO CHANGE TO THE PR --
# which is the proof that nothing was ever wrong with the head.
#
# THE WINDOW IS MEASURED, NOT CHOSEN. Over the 30 merged `dev` PRs sampled in
# omnibase_infra, 16 exhibited this shape; every one recovered, the slowest in
# 6.8 minutes, the median in 1.9. 20 minutes is ~3x the slowest observed and
# still well under this poller's own deadline.
#
# THIS RELAXES NOTHING THAT WAS EVER A STABLE VERDICT: a red older than the
# window still fails, an absent/unparseable/future `completed_at` still fails,
# `timed_out` and `action_required` are untouched, a missing clock restores the
# strict pre-grace reading, the poller's deadline still converts a sustained
# PENDING into FAILURE, and NOTHING here can resolve a context green -- only a
# real green check-run can.
EXTERNAL_FAILURE_SUPERSESSION_GRACE_S: int = 1200

#: Conclusions a re-run of the same producer can replace, and which therefore
#: get the OMN-17864 window. `failure` is the measured companion race.
#: `skipped` is the same race reached by a different route, measured on
#: omnibase_infra#3793: a producer whose job `needs:` a gate that failed for the
#: same unmerged companion is SKIPPED rather than run, so its row is a statement
#: about its DEPENDENCY, never about this head. Its rerun concluded `success` 38
#: seconds after `CI Summary` had already recorded FAILURE on the stale skip.
#:
#: THIS DOES NOT REOPEN THE SKIP-AS-PASS VECTOR (OMN-15057 / OMN-14854). That
#: vector is `skipped` read as SUCCESS. Here it is read as NO VERDICT YET: the
#: context is held pending, a real verdict may supersede it, and if none arrives
#: it still FAILS at the window. The L4 bar is unchanged -- only `success` ever
#: passes there.
#:
#: `cancelled` is absent deliberately: it has its own, shorter window
#: (:data:`CANCELLED_SUPERSESSION_GRACE_S`). `timed_out` and `action_required`
#: are absent because neither is produced by a producer that an automatic re-run
#: replaces.
SUPERSEDABLE_CONCLUSIONS: frozenset[str] = frozenset({"failure", "skipped"})

#: OMN-20522 -- non-success terminal conclusions held pending while a NEWER run
#: of the same producer workflow on the same head is unfinished (see
#: :func:`_producer_rerun_in_flight`). `timed_out` and `action_required` stay
#: strict exactly as in :data:`SUPERSEDABLE_CONCLUSIONS`: neither is produced by
#: a producer an automatic re-run replaces.
PRODUCER_HELD_CONCLUSIONS: frozenset[str] = frozenset(
    {"cancelled", "failure", "skipped"}
)

#: The Actions run id inside a check-run ``details_url``
#: (``.../actions/runs/<run_id>/job/<job_id>``). The check-runs payload carries
#: no workflow identity, only this.
_DETAILS_URL_RUN_ID = re.compile(r"/actions/runs/(\d+)(?:/|$)")

# OMN-17427 — LAYER 5: default-deny over the head's external check-runs.
# Layers 1-3 own this run's jobs; layer 4 only looks up registered contexts.
# Every remaining name is judged here, including rows with unknown provenance.
# The polarity matters: only a KNOWN non-PR event exempts a row.
SWEEP_NON_PR_EVENTS: frozenset[str] = frozenset(_TABLES["sweep_non_pr_events"])
SWEEP_GOOD_CONCLUSIONS: frozenset[str] = frozenset({"success"})


@dataclass(frozen=True)
class SweepExclusion:
    """A reasoned, ticketed, dated and expiring exception to the strict sweep."""

    reason: str
    ticket: str
    added: str
    expires: str


SWEEP_EXCLUSION_MAX_DAYS: int = 90

# The registry is data, in ci_summary_sweep_exclusions.json beside this file (stdlib
# json: no third-party packages); entries carry reason, ticket, added date and expiry.
# The key ``advisory_apps`` (OMN-27799) lists App slugs: ci.yml drops their rows first.
SWEEP_EXCLUSIONS_FILE = Path(__file__).with_name("ci_summary_sweep_exclusions.json")


def load_sweep_exclusions(path: Path) -> dict[str, SweepExclusion]:
    """Read the exclusion registry; a malformed file raises and fails the gate."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {n: SweepExclusion(**f) for n, f in raw.items() if n != "advisory_apps"}


EXTERNAL_SWEEP_EXCLUSIONS: dict[str, SweepExclusion] = load_sweep_exclusions(
    SWEEP_EXCLUSIONS_FILE
)

# Per-check advisory or blocking mode is data (ruling 2026-11-08): the contract names
# each mode and the conclusions it adds to success, the overlay declares each check's
# mode. A neutral passes only for a declared-advisory check; undeclared stays denied.
# A missing, unparsable or malformed file refuses the gate and admits nothing.
CHECK_MODES_FILES = [
    Path(__file__).with_name(f"ci_summary_external_check_modes{part}.json")
    for part in (".contract", "")
]


def load_check_modes(contract: Path, overlay: Path) -> tuple[dict, list[str]]:
    # Returns (conclusions each declared check adds to success, refusals).
    try:
        spec = json.loads(contract.read_text(encoding="utf-8"))
        decls = json.loads(overlay.read_text(encoding="utf-8"))
        modes = {m: frozenset(c) for m, c in spec["modes"].items()}
        need = sorted({"mode", *spec["entry_fields"]})
        bad = {
            n
            for n, e in decls.items()
            if not isinstance(e, dict)
            or not all(isinstance(e.get(f), str) and e[f].strip() for f in need)
            or e["mode"] not in modes
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return {}, [f"unreadable or malformed: {exc!r}"]
    return {n: modes[e["mode"]] for n, e in decls.items() if n not in bad}, [
        f"{n}: needs non-empty text {', '.join(need)} and a declared mode"
        for n in sorted(bad)
    ]


_SWEEP_TICKET_RE = re.compile(r"^OMN-\d+$")
_SWEEP_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CANCELLED_WITHOUT_REPLACEMENT = "cancelled_without_replacement"


EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_PENDING = 2


@dataclass(frozen=True)
class JobState:
    """The latest-attempt state of a single workflow job."""

    name: str
    status: str  # queued | in_progress | completed | waiting | ...
    conclusion: str | None  # success | failure | cancelled | skipped | timed_out | None
    run_attempt: int
    # ISO-8601; the instant this row concluded. Populated for L4 check-run rows
    # (the supersession windows are measured against it) and left ``None`` for
    # in-run job rows, which no window applies to.
    completed_at: str | None = None


def _row_status(raw: dict[str, object]) -> str:
    """Return a job or check-run row's status, reading a ghost row as completed.

    OMN-19998: GitHub can leave a finished row at ``in_progress`` while its
    ``conclusion`` and ``completed_at`` are already set. On 2026-10-16 the
    "Doc-Content Scan" row of a dev push run sat that way (conclusion success,
    completed_at 07:54:33Z) for the whole 130m poll window, so CI Summary failed
    closed on a job that had passed. A row carrying BOTH terminal fields is
    judged as completed under the unchanged rules; a row missing either one
    stays running.
    """
    status = str(raw.get("status") or "")
    conclusion = raw.get("conclusion")
    completed_at = raw.get("completed_at")
    if status != "completed" and all(
        isinstance(v, str) and v for v in (conclusion, completed_at)
    ):
        return "completed"
    return status


def _job_states(
    jobs: list[dict[str, object]],
    *,
    run_attempt: int | None = None,
) -> list[JobState]:
    """Return authoritative job rows while preserving same-attempt duplicates.

    When ``run_attempt`` is provided, only rows from that workflow attempt are
    considered. This prevents stale failed/cancelled rows from an earlier
    attempt from becoming authoritative for a current rerun. The one exception
    is a ``success`` row of an earlier attempt for a name the current attempt
    has no row for: a re-run of only the failed jobs leaves every job that
    passed on its earlier-attempt row, and that row is the job's answer.
    Without it a failed-only re-run reads every passed gate as missing and
    stays PENDING until the poll deadline.

    Without ``run_attempt``, only the latest observed attempt for each job name
    is authoritative. Multiple rows for the same job name and same attempt are
    preserved so the default-deny sweep cannot hide a failed duplicate behind a
    later successful duplicate row.
    """

    states: list[JobState] = []
    for raw in jobs:
        name = str(raw.get("name") or "")
        if not name:
            continue
        raw_attempt = raw.get("run_attempt")
        try:
            attempt = int(raw_attempt) if isinstance(raw_attempt, (int, str)) else 1
        except (TypeError, ValueError):
            attempt = 1
        if run_attempt is not None and attempt > run_attempt:
            continue
        conclusion = raw.get("conclusion")
        states.append(
            JobState(
                name=name,
                # OMN-24562: an in-run job row whose conclusion is set is done,
                # whatever status it still reads (omnibase_infra runs
                # 45566676848 and 45561122045 held ``in_progress`` beside
                # ``success`` for 30-80 minutes with no completed_at). A row
                # with no conclusion keeps its status and still waits.
                status="completed" if conclusion is not None else _row_status(raw),
                conclusion=None if conclusion is None else str(conclusion),
                run_attempt=attempt,
            )
        )

    newest: dict[str, int] = {}
    for state in states:
        newest[state.name] = max(newest.get(state.name, 0), state.run_attempt)
    # A row older than the requested attempt answers only as a completed success.
    return [
        state
        for state in states
        if state.run_attempt == newest[state.name]
        and (run_attempt in (None, state.run_attempt) or state.conclusion == "success")
    ]


def dedup_latest(
    jobs: list[dict[str, object]],
    *,
    run_attempt: int | None = None,
) -> dict[str, JobState]:
    """Collapse authoritative job rows to one entry per job name.

    This is used for aggregate gate completeness reporting. The default-deny
    failure sweep intentionally uses :func:`_job_states` directly so duplicate
    same-attempt rows remain visible.
    """

    return {s.name: s for s in _job_states(jobs, run_attempt=run_attempt)}


def _is_skipped_row(raw: dict[str, object]) -> bool:
    """True for a completed check-run whose conclusion is ``skipped``."""

    return (
        _row_status(raw) == "completed"
        and str(raw.get("conclusion") or "") == "skipped"
    )


def _skip_partition_key(raw: dict[str, object]) -> tuple[str, str]:
    """Partition key for skip supersession: ``(context name, head SHA)``.

    The head SHA is load-bearing, not decoration. A ``skipped`` row is only a
    re-trigger artifact when a non-skipped row exists for the same name ON THE
    SAME HEAD; a non-skipped row on a DIFFERENT head is a verdict about a
    different commit and must not clear it. Partitioning by name alone would
    let a ``success`` recorded on an earlier head silently suppress a
    ``skipped`` on the head actually being gated — the exact skip-as-pass
    vector (OMN-15057 / OMN-14854) the strict external bar exists for.

    Rows carrying no ``head_sha`` field all share the ``""`` partition, so a
    payload without head SHAs behaves exactly as it did before this guard.
    Unreachable through the sanctioned caller — it fetches
    ``commits/{sha}/check-runs`` for one head — but the safety of that rested
    on convention, and this makes it a property of the function.
    """

    return (str(raw.get("name") or ""), str(raw.get("head_sha") or ""))


def drop_superseded_skips(
    check_runs: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Drop ``skipped`` rows for a ``(name, head_sha)`` that also carries a
    non-skipped row (OMN-18062).

    MECHANISM this closes, measured on onex_change_control#8709 (2026-09-08): a
    ``gh pr edit`` of the PR body fires a SECOND ``pull_request`` run of a
    workflow whose ``types:`` include ``edited``. A job in that run whose own
    ``if:`` excludes ``edited`` is SKIPPED, and GitHub writes a FRESH check-run
    with conclusion ``skipped`` onto the same, unchanged head SHA where that
    very job reported ``success`` 64 seconds earlier. Latest-wins resolution in
    :func:`_external_check_states` picks the skip, L4 admits only ``success``
    (see :data:`EXPECTED_EXTERNAL_CONTEXTS`), and ``CI Summary`` fails closed on
    a head nothing regressed on. Re-running ``CI Summary`` cannot clear it — the
    skip is and stays the newest row for that name — so only a new head SHA can,
    and every lane that edits a PR body (OCC autobind stamps, union-resolves)
    pays a re-push cycle.

    A ``skipped`` row is evidence about a WORKFLOW RUN — a job's ``if:`` was
    false for that run's event — not about the head. When a non-skipped row for
    the same name exists on the same head, that row is the verdict about the
    head and the skip is a re-trigger artifact.

    What this deliberately does NOT relax:

    * ``skipped`` with **no** non-skipped row for that name still stands and
      still fails closed — a producer whose ``if:`` was false for the whole life
      of the head never ran, which is exactly the skip-as-pass vector
      (OMN-15057 / OMN-14854) the strict external bar exists for.
    * A ``failure`` (or ``cancelled``) after a ``success`` still wins on
      recency — a failure IS a verdict about the head.
    * A still-running row is non-skipped, so a later skip can never suppress
      PENDING into a stale green.
    * A skip on a DIFFERENT head SHA. Supersession is partitioned by
      ``(name, head_sha)``, not by name alone — see
      :func:`_skip_partition_key`.
    """

    non_skipped_keys = {
        _skip_partition_key(raw)
        for raw in check_runs
        if str(raw.get("name") or "") and not _is_skipped_row(raw)
    }
    return [
        raw
        for raw in check_runs
        if not (_is_skipped_row(raw) and _skip_partition_key(raw) in non_skipped_keys)
    ]


def drop_replaced_run_skips(
    check_runs: list[dict[str, object]],
    workflow_runs: list[dict[str, object]] | None,
) -> list[dict[str, object]]:
    # Drop ``skipped`` rows of a run that a newer completed run of the same
    # workflow on the same head replaced (OMN-28303).
    #
    # A draft skips every job, under ``<name> (draft, not run)`` for a required
    # one and under the bare caller name for a reusable call. The run that
    # ``ready_for_review`` starts never posts those names again, so without this
    # the strict sweep fails every readied pull request on them. An unread run
    # list, a newer unfinished run or any other conclusion keeps the row.
    runs = {int(str(run.get("id") or 0)): run for run in workflow_runs or []}

    def replaced(raw: dict[str, object]) -> bool:
        old = runs.get(check_run_workflow_run_id(raw) or 0)
        return old is not None and any(
            new.get("workflow_id") == old.get("workflow_id")
            and new.get("head_sha") == old.get("head_sha") == raw.get("head_sha")
            and new.get("status") == "completed"
            and str(new.get("event", "")).startswith("pull_request")
            and str(new.get("created_at") or "") > str(old.get("created_at") or "")
            for new in runs.values()
        )

    return [raw for raw in check_runs if not (_is_skipped_row(raw) and replaced(raw))]


def _external_check_states(
    check_runs: list[dict[str, object]],
) -> dict[str, JobState]:
    """Collapse ``commits/{sha}/check-runs`` rows to one entry per check-run name.

    That endpoint has no ``run_attempt`` field like the Actions jobs endpoint —
    a rerun instead POSTs a new check-run row under the same name. Resolution
    is **latest wins** by ``(started_at, id)`` — deliberately the same rule
    GitHub itself applies when deciding a required status check from several
    same-named check-runs on one SHA — so a stale failed rerun can never
    outrank a fresh success, mirroring the run-attempt dedup used for in-run
    jobs above.

    OMN-16332 ADDED THE ``id`` COMPONENT. ``started_at`` alone is only
    second-granular, and this function previously resolved a tie by keeping
    whichever row came LAST IN THE PAYLOAD ARRAY. The check-runs endpoint makes
    no ordering guarantee, so a tie between two same-second rows was decided by
    a non-signal: a stale failure arriving last silently outranked the success
    beside it. The check-run ``id`` is monotonically increasing and orders those
    rows by actual creation, so nothing is left to array position. Rows with no
    ``id`` sort as ``0`` and therefore lose a tie to any row that has one,
    rather than winning it by position.

    A stricter "most-blocking across all same-named runs" rule was measured in
    omnibase_infra and REJECTED: because check-runs accumulate on a SHA forever,
    most-blocking makes any transient red permanent and removes re-run as a
    recovery path. Latest-wins is the measured choice, not the convenient one.

    Rows are read after :func:`drop_superseded_skips`, so a re-trigger skip
    cannot supersede a real conclusion already recorded for that name on this
    head (OMN-18062).
    """

    best: dict[str, JobState] = {}
    ordering: dict[str, tuple[str, int]] = {}
    for raw in drop_superseded_skips(check_runs):
        name = str(raw.get("name") or "")
        if not name:
            continue
        try:
            run_id = int(str(raw.get("id") or 0))
        except (TypeError, ValueError):
            run_id = 0
        key = (str(raw.get("started_at") or ""), run_id)
        if name in ordering and key <= ordering[name]:
            continue
        conclusion = raw.get("conclusion")
        completed_at = raw.get("completed_at")
        ordering[name] = key
        best[name] = JobState(
            name=name,
            status=_row_status(raw),
            conclusion=None if conclusion is None else str(conclusion),
            run_attempt=1,
            completed_at=None if completed_at is None else str(completed_at),
        )
    return best


def _parse_timestamp(raw: str | None) -> datetime | None:
    """Parse a GitHub ISO-8601 ``Z`` timestamp, or ``None`` if unreadable."""

    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _within(state: JobState, now: datetime | None, grace_s: int) -> bool:
    """True when ``state`` concluded within ``grace_s`` either side of ``now``.

    The symmetric bound is not sloppiness. A ``completed_at`` slightly in the
    future is ordinary clock skew between GitHub and the runner and must stay
    provisional; a ``completed_at`` further in the future than the window is a
    clock so wrong the row cannot be reasoned about, and fails now rather than
    waiting forever on it.
    """

    if now is None:
        return False
    completed = _parse_timestamp(state.completed_at)
    if completed is None:
        return False
    return -grace_s <= (now - completed).total_seconds() <= grace_s


def cancellation_is_provisional(state: JobState, now: datetime | None) -> bool:
    """True while a ``cancelled`` L4 row is still awaiting its replacement.

    OMN-18355. See :data:`CANCELLED_SUPERSESSION_GRACE_S` for the mechanism.
    """

    if state.conclusion != "cancelled":
        return False
    return _within(state, now, CANCELLED_SUPERSESSION_GRACE_S)


def supersedable_verdict_is_provisional(state: JobState, now: datetime | None) -> bool:
    """True while a supersedable L4 row is inside its re-run window.

    OMN-17864. See :data:`SUPERSEDABLE_CONCLUSIONS` for which conclusions
    qualify and why, and :data:`EXTERNAL_FAILURE_SUPERSESSION_GRACE_S` for the
    measurement behind the window.
    """

    if state.conclusion not in SUPERSEDABLE_CONCLUSIONS:
        return False
    return _within(state, now, EXTERNAL_FAILURE_SUPERSESSION_GRACE_S)


def verdict_is_provisional(state: JobState, now: datetime | None) -> bool:
    """True when this row is a verdict an automatic replacement is due to replace.

    The union of the two windows, and the single place the poller's "keep
    waiting" decision is made, so the two cannot drift apart.

    FAIL-CLOSED IN EVERY UNCERTAIN CASE:

    * ``now is None`` (no clock supplied) -> not provisional -> fails now, so a
      caller that forgets the time enforces the OLD, stricter behaviour.
    * an absent or unparseable ``completed_at`` -> not provisional -> fails now.
    * a row older than its window -> not provisional -> fails now.
    * a ``completed_at`` further in the FUTURE than its window -> fails now.
    * a conclusion in neither graced set -> fails now.

    And the poller's own deadline still converts a sustained PENDING into
    FAILURE, so nothing here can make a required context green or absent.
    """

    return cancellation_is_provisional(state, now) or (
        supersedable_verdict_is_provisional(state, now)
    )


def _suite_rerun_in_flight(
    check_runs: list[dict[str, object]],
    name: str,
    state: JobState,
) -> bool:
    """True when ``state``'s own check suite has a newer row still running.

    OMN-20427, measured on omnibase_core#1873. A whole-run rerun of the
    producer workflow and of ``CI Summary`` started in the same second
    (23:46:43Z). The producer's first new row (``occ-preflight / eligibility``)
    was ``in_progress`` from 23:46:47Z, but the re-run of ``DB ownership CI
    twin (B1)`` waits on it via ``needs:``, so for those seconds the latest
    ``DB ownership`` row on the head was still the attempt-1 ``skipped`` row
    from 23:06:32Z -- 40 minutes old, outside every window above. ``CI
    Summary`` recorded FAILURE at 23:47:03Z; the replacement row concluded
    ``success`` at 23:47:53Z.

    A row whose check suite has a sibling that STARTED AFTER this row completed
    and has NOT completed is a statement about the previous attempt of a run
    that is executing again right now. It is held pending, never passed: only
    a real ``success`` row resolves the context, and the poller's deadline
    still converts a sustained PENDING into FAILURE.

    FAIL-CLOSED: a row with no ``check_suite.id``, or an unparseable
    ``completed_at``, is never held.
    """

    target = _find_check_run(check_runs, name, state)
    suite_id = _check_suite_id(target) if target is not None else None
    completed = _parse_timestamp(state.completed_at)
    if suite_id is None or completed is None:
        return False
    for raw in check_runs:
        if _row_status(raw) == "completed":
            continue
        if _check_suite_id(raw) != suite_id:
            continue
        started = _parse_timestamp(str(raw.get("started_at") or "") or None)
        if started is not None and started >= completed:
            return True
    return False


def _producer_rerun_in_flight(
    check_runs: list[dict[str, object]],
    name: str,
    state: JobState,
    workflow_runs: list[dict[str, object]] | None,
) -> bool:
    """True when ``state``'s producer workflow has a newer run not yet completed.

    OMN-20522, measured twice on omnibase_core: #1881 (head ``4ba4fdba``) and
    #1869 (head ``f7402aa6``). A ``cancelled`` row is the previous run's answer;
    its replacement is already executing but its own row for this context does
    not exist yet, because the producer's job ``needs:`` an upstream job. On
    #1881 the replacement lived in a DIFFERENT check suite from the stale row
    (so :func:`_suite_rerun_in_flight` cannot see it) and the stale row was 604 s
    old against a 600 s window; ``CI Summary`` recorded FAILURE 43 s before the
    replacement's row concluded ``success``. On #1869 the replacement was a
    later ATTEMPT of the same run.

    The check-runs payload carries no workflow identity, only ``details_url``
    (``.../actions/runs/<run_id>/job/<job_id>``). ``workflow_runs`` is the
    ``actions/runs?head_sha=`` list, which maps a run id to its ``workflow_id``.
    The row is held when a run of that workflow on that head is not
    ``completed``, was triggered by the same event, and is either a higher run id, or the row's own run id
    re-started (``run_started_at``) after the row concluded.

    Held pending, never passed: only a real ``success`` row resolves the
    context, and the poller's deadline still converts a sustained PENDING into
    FAILURE.

    FAIL-CLOSED: no runs list, a conclusion outside
    :data:`PRODUCER_HELD_CONCLUSIONS`, a row whose run id cannot be parsed or
    whose run is not in the list, a run with no ``workflow_id``, a run on
    another head, or a run whose status is absent, is never held.
    """

    if not workflow_runs or state.conclusion not in PRODUCER_HELD_CONCLUSIONS:
        return False
    target = _find_check_run(check_runs, name, state)
    completed = _parse_timestamp(state.completed_at)
    if target is None or completed is None:
        return False
    match = _DETAILS_URL_RUN_ID.search(str(target.get("details_url") or ""))
    if match is None:
        return False
    stale_run_id = int(match.group(1))
    head_sha = str(target.get("head_sha") or "")

    def _workflow_id(run: dict[str, object]) -> str | None:
        raw = run.get("workflow_id")
        return None if raw is None else str(raw)

    own = next(
        (run for run in workflow_runs if str(run.get("id")) == str(stale_run_id)),
        None,
    )
    workflow_id = None if own is None else _workflow_id(own)
    if own is None or workflow_id is None:
        return False
    event = str(own.get("event") or "")
    for run in workflow_runs:
        if _workflow_id(run) != workflow_id:
            continue
        if str(run.get("event") or "") != event:
            continue
        run_head = str(run.get("head_sha") or "")
        if head_sha and run_head and run_head != head_sha:
            continue
        status = str(run.get("status") or "")
        if not status or status == "completed":
            continue
        try:
            run_id = int(str(run.get("id")))
        except ValueError:
            continue
        if run_id > stale_run_id:
            return True
        if run_id == stale_run_id:
            started = _parse_timestamp(str(run.get("run_started_at") or "") or None)
            if started is not None and started > completed:
                return True
    return False


def _find_check_run(
    check_runs: list[dict[str, object]], name: str, state: JobState
) -> dict[str, object] | None:
    """The raw row ``state`` was collapsed from (same name, status, completion)."""

    return next(
        (
            raw
            for raw in check_runs
            if str(raw.get("name") or "") == name
            and str(raw.get("completed_at") or "") == (state.completed_at or "")
            and _row_status(raw) == state.status
        ),
        None,
    )


def _check_suite_id(raw: dict[str, object]) -> int | None:
    """The ``check_suite.id`` of a check-run row, or ``None`` if absent."""

    suite = raw.get("check_suite")
    if not isinstance(suite, dict):
        return None
    try:
        return int(str(suite.get("id")))
    except (TypeError, ValueError):
        return None


def _template_row_replaced(
    check_runs: list[dict[str, object]],
    name: str,
    state: JobState,
    workflow_runs: list[dict[str, object]] | None,
) -> bool | None:
    """OMN-27895: judge a cancelled row whose name holds an unexpanded matrix template.

    A run cancelled before its matrix expanded leaves ``Tests (Split ${{ matrix.split }})``;
    the expanded jobs of the same workflow on the same head hold the answer. ``True``:
    all of them succeeded (replaced). ``None``: one is still running (held). ``False``:
    one concluded otherwise, or none exists, or the row is not such a row.
    """

    target = _find_check_run(check_runs, name, state)
    if state.conclusion != "cancelled" or "${{" not in name or target is None:
        return False
    flow = {str(r.get("id")): r.get("workflow_id") for r in workflow_runs or []}
    prefix = name.split("${{", 1)[0].strip()
    wf = {
        id(raw): flow.get(m.group(1))
        for raw in check_runs
        if (m := _DETAILS_URL_RUN_ID.search(str(raw.get("details_url") or "")))
    }
    rows = [
        raw
        for raw in check_runs
        if wf.get(id(raw)) is not None
        and wf[id(raw)] == wf.get(id(target))
        and "${{" not in str(raw.get("name"))
        and str(raw.get("name")).startswith(prefix)
        and raw.get("head_sha") == target.get("head_sha")
    ]
    states = _external_check_states(rows).values()
    if any(s.status != "completed" for s in states):
        return None
    return bool(states) and all(s.conclusion == "success" for s in states)


def provisional_external_verdicts(
    check_runs: list[dict[str, object]],
    *,
    expected: tuple[str, ...] = EXPECTED_EXTERNAL_CONTEXTS,
    now: datetime | None = None,
    workflow_runs: list[dict[str, object]] | None = None,
) -> list[str]:
    """The subset of ``expected`` held pending by a due automatic replacement.

    Reporting only. The poller's log is the diagnostic surface for a wedged PR,
    and "pending because a red is about to be re-run" must not read the same as
    "pending because nothing has started".
    """

    _failures, pending = evaluate_external(
        check_runs, expected=expected, now=now, workflow_runs=workflow_runs
    )
    latest = _external_check_states(check_runs)
    return [n for n in pending if (st := latest.get(n)) and st.status == "completed"]


def evaluate_external(
    check_runs: list[dict[str, object]],
    *,
    expected: tuple[str, ...] = EXPECTED_EXTERNAL_CONTEXTS,
    now: datetime | None = None,
    workflow_runs: list[dict[str, object]] | None = None,
) -> tuple[list[str], list[str]]:
    """Return ``(failures, missing_or_pending)`` for L4 EXPECTED_EXTERNAL_CONTEXTS.

    STRICT success-only, mirroring :data:`STRICT_SUCCESS_JOBS`: each name in
    ``expected`` must be present with ``status == 'completed'`` and
    ``conclusion == 'success'``. Absent, still-running, skipped, failed, and
    cancelled are never a silent pass — absent/still-running is
    missing-or-pending (poll again, fail-closed at the caller's deadline);
    everything else present+completed+not-success is a failure.

    OMN-17864 / OMN-18355: a non-success row still inside its re-run window
    (:func:`verdict_is_provisional`) is missing-or-pending rather than a
    failure — a replacement is demonstrably due and the poller should look
    again. Nothing here can make such a row SUCCEED: it stays out of the
    success path, it is re-read on the next poll, and it fails as soon as its
    window closes. ``now`` is the observation time those windows are measured
    against; omitting it is the strict, pre-OMN-17864 reading.

    OMN-20522: a ``cancelled``/``failure``/``skipped`` row is also
    missing-or-pending while a NEWER run of the same producer workflow on the
    same head is not completed (:func:`_producer_rerun_in_flight`), whatever its
    age. ``workflow_runs`` is the ``actions/runs?head_sha=`` list; omitting it
    is today's reading.
    """

    latest = _external_check_states(check_runs)
    failures: list[str] = []
    missing_or_pending: list[str] = []
    for name in expected:
        st = latest.get(name)
        if st is None or st.status != "completed":
            missing_or_pending.append(name)
        elif st.conclusion == "success":
            continue
        elif (
            verdict_is_provisional(st, now)
            or _suite_rerun_in_flight(check_runs, name, st)
            or _producer_rerun_in_flight(check_runs, name, st, workflow_runs)
        ):
            missing_or_pending.append(name)
        else:
            failures.append(name)
    return sorted(failures), sorted(missing_or_pending)


def _parse_exclusion_date(raw: object) -> date | None:
    """Parse a ``YYYY-MM-DD`` exclusion date, or ``None`` if unreadable."""

    if not isinstance(raw, str) or not _SWEEP_DATE_RE.fullmatch(raw.strip()):
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def validate_sweep_exclusions(
    exclusions: Mapping[str, object],
) -> list[str]:
    """Refusal reasons for malformed :data:`EXTERNAL_SWEEP_EXCLUSIONS` entries.

    A non-empty return FAILS the gate. That is the point: an exclusion nobody
    could have reviewed is worse than no exclusion, because it reads as a
    considered decision. The four fields are checked for PRESENCE and SHAPE
    only — no check here can tell whether a reason is a good one.

    Expiry is deliberately NOT a finding. An entry past its date is not
    malformed, it is spent: :func:`active_sweep_exclusions` drops it and the
    name is swept again, so the gate RE-ARMS rather than breaking. The repo's
    own suite pins the shipped entries against a fixed observation time.
    """

    findings: list[str] = []
    for name, entry in sorted(exclusions.items()):
        if not isinstance(entry, SweepExclusion):
            findings.append(f"{name}: not a SweepExclusion instance")
            continue
        findings.extend(_validate_exclusion_fields(name, entry))
    return findings


def _validate_exclusion_fields(
    name: str,
    entry: SweepExclusion,
) -> list[str]:
    """Validate the reason, owner and bounded expiry of a sweep exclusion."""

    findings: list[str] = []
    if not isinstance(entry.reason, str) or not entry.reason.strip():
        findings.append(f"{name}: reason is empty")
    if not isinstance(entry.ticket, str) or not _SWEEP_TICKET_RE.fullmatch(
        entry.ticket.strip()
    ):
        findings.append(
            f"{name}: ticket {entry.ticket!r} is not an OMN-<number> reference"
        )
    added = _parse_exclusion_date(entry.added)
    expires = _parse_exclusion_date(entry.expires)
    if added is None:
        findings.append(f"{name}: added {entry.added!r} is not a YYYY-MM-DD date")
    if expires is None:
        findings.append(f"{name}: expires {entry.expires!r} is not a YYYY-MM-DD date")
    if added is not None and expires is not None:
        if expires <= added:
            findings.append(
                f"{name}: expires {entry.expires} is not after added {entry.added}"
            )
        elif (expires - added).days > SWEEP_EXCLUSION_MAX_DAYS:
            findings.append(
                f"{name}: window {(expires - added).days}d exceeds the "
                f"{SWEEP_EXCLUSION_MAX_DAYS}d cap"
            )
    return findings


def active_sweep_exclusions(
    exclusions: Mapping[str, object],
    *,
    now: datetime | None,
) -> tuple[frozenset[str], tuple[str, ...]]:
    """Return ``(names still excluding, names whose entry has expired)``.

    An entry excludes on every day STRICTLY BEFORE its ``expires`` date, and
    stops on that date. ``now is None`` excludes NOTHING — a caller with no
    clock cannot judge an expiry, and the fail-closed answer to that is to
    enforce, which is the same rule :func:`cancellation_is_provisional` applies
    to a missing clock.
    """

    if now is None:
        return frozenset(), tuple(sorted(exclusions))
    today = now.date()
    active: set[str] = set()
    expired: list[str] = []
    for name, entry in exclusions.items():
        if not isinstance(entry, SweepExclusion):
            expired.append(name)
            continue
        expires = _parse_exclusion_date(entry.expires)
        if (
            _validate_exclusion_fields(name, entry)
            or expires is None
            or today >= expires
        ):
            expired.append(name)
        else:
            active.add(name)
    return frozenset(active), tuple(sorted(expired))


def check_run_event_index(
    workflow_runs: list[dict[str, object]] | None,
) -> dict[int, str]:
    """Index triggering events by Actions run id; an absent index exempts nothing."""

    index: dict[int, str] = {}
    for raw in workflow_runs or []:
        try:
            run_id = int(str(raw.get("id") or 0))
        except (TypeError, ValueError):
            continue
        event = str(raw.get("event") or "")
        if run_id and event:
            index[run_id] = event
    return index


def check_run_workflow_run_id(raw: dict[str, object]) -> int | None:
    """Read Actions provenance from the row's URLs or its check suite."""

    for key in ("html_url", "details_url"):
        match = _DETAILS_URL_RUN_ID.search(str(raw.get(key) or ""))
        if match:
            return int(match.group(1))
    suite = raw.get("check_suite")
    if isinstance(suite, dict):
        run = suite.get("workflow_run")
        run_id = (
            run.get("id") if isinstance(run, dict) else suite.get("workflow_run_id")
        )
        try:
            return int(str(run_id))
        except (TypeError, ValueError):
            pass
    return None


def resolve_check_run_event(
    raw: dict[str, object], events: dict[int, str]
) -> str | None:
    """Unknown provenance is swept, including App rows and missing run ids.

    OMN-20074 (run 39816629238): a run id missing from the index is unread provenance;
    the sweep holds its non-success verdict provisional until the index settles.
    """

    run_id = check_run_workflow_run_id(raw)
    return None if run_id is None else events.get(run_id)


def _sweep_failure_reason(name: str, state: JobState, now: datetime | None) -> str:
    """One refusal line, naming the remedy when the remedy is a re-run.

    Every other conclusion reports as ``<name> (<conclusion>)``. A settled
    cancellation reports its own token plus how long past the grace it is, so
    the line says what to do rather than only what happened.
    """

    if state.conclusion != "cancelled":
        live = f" while status is {state.status}" if state.status != "completed" else ""
        return f"{name} ({state.conclusion}{live})"
    completed = _parse_timestamp(state.completed_at)
    if completed is None or now is None:
        return (
            f"{name} ({CANCELLED_WITHOUT_REPLACEMENT}: no replacement row on this "
            f"head and no readable completion time; re-run the producer)"
        )
    age_s = int((now - completed).total_seconds())
    return (
        f"{name} ({CANCELLED_WITHOUT_REPLACEMENT}: cancelled {age_s}s ago, past the "
        f"{CANCELLED_SUPERSESSION_GRACE_S}s re-run grace, and no replacement row "
        f"exists on this head; re-running the producer clears it)"
    )


def evaluate_external_sweep(
    check_runs: list[dict[str, object]] | None,
    *,
    expected: tuple[str, ...],
    in_run_names: frozenset[str],
    self_name: str,
    exclusions: dict[str, SweepExclusion],
    events: dict[int, str],
    now: datetime | None,
    own_run_ids: frozenset[int] = frozenset(),
    workflow_runs: list[dict[str, object]] | None = None,
    self_run_ids: frozenset[int] = frozenset(),
) -> tuple[list[str], list[str], list[str], list[str], list[str]]:
    """Return failures, running, judged, excluded and provisional layer-5 names.

    OMN-17427: only success passes. Running rows and due replacements hold
    PENDING, bounded by the poller's deadline. An omitted clock admits no
    exclusions and grants no time-based grace.
    OMN-20074 (run 39816629238): unread run-index provenance also holds
    non-success verdicts PENDING, bounded by the same deadline.
    """

    accounted = frozenset(expected) | in_run_names | {self_name}
    # OMN-27895: the polling run is never the replacement in flight.
    live_runs = [r for r in workflow_runs or [] if r.get("id") not in self_run_ids]
    active, _expired = active_sweep_exclusions(exclusions, now=now)
    check_modes, mode_refusals = load_check_modes(*CHECK_MODES_FILES)
    # Scope before collapsing so a non-PR run cannot hide a PR verdict under
    # the same name. Retain core's skip supersession and latest-wins policy.
    rows = [
        raw
        for raw in drop_replaced_run_skips(check_runs or [], workflow_runs)
        if str(raw.get("name") or "") not in accounted
        and check_run_workflow_run_id(raw) not in own_run_ids
        and resolve_check_run_event(raw, events) not in SWEEP_NON_PR_EVENTS
    ]
    unread_names = {
        str(raw.get("name") or "")
        for raw in rows
        if (run_id := check_run_workflow_run_id(raw)) is not None
        and run_id not in events
    }
    # A row a declared-advisory check's mode admits lands in ``excluded`` as
    # "name (conclusion, declared advisory)"; an unreadable registry is a failure.
    failures = [f"check-mode registry {r}" for r in mode_refusals]
    running: list[str] = []
    swept: list[str] = []
    excluded: list[str] = []
    provisional: list[str] = []
    for name, state in sorted(_external_check_states(rows).items()):
        if name in active:
            excluded.append(name)
            continue
        swept.append(name)
        if state.status != "completed":
            running.append(name)
        elif state.conclusion in SWEEP_GOOD_CONCLUSIONS:
            continue
        elif state.conclusion in check_modes.get(name, ()):
            excluded.append(f"{name} ({state.conclusion}, declared advisory)")
        elif (
            template := _template_row_replaced(
                check_runs or [], name, state, workflow_runs
            )
        ) is True:
            continue
        elif (
            template is None
            or name in unread_names
            or verdict_is_provisional(state, now)
            or _suite_rerun_in_flight(check_runs or [], name, state)
            or _producer_rerun_in_flight(check_runs or [], name, state, live_runs)
        ):
            provisional.append(name)
        else:
            failures.append(_sweep_failure_reason(name, state, now))
    return failures, running, swept, excluded, provisional


def evaluate(
    jobs: list[dict[str, object]],
    *,
    run_attempt: int | None = None,
    self_name: str = SELF_JOB_NAME,
    gate_jobs: tuple[str, ...] = GATE_JOBS,
    allowlist: frozenset[str] = SOFT_ALLOWLIST,
    required_validator_jobs: tuple[str, ...] = SPEC_REQUIRED_VALIDATOR_JOBS,
    external_check_runs: list[dict[str, object]] | None = None,
    external_contexts: tuple[str, ...] = EXPECTED_EXTERNAL_CONTEXTS,
    now: datetime | None = None,
    workflow_runs: list[dict[str, object]] | None = None,
    sweep_exclusions: dict[str, SweepExclusion] | None = None,
) -> tuple[int, str]:
    """Return ``(exit_code, human_report)`` for the current job snapshot.

    ``now`` is the observation time the OMN-17864 / OMN-18355 supersession
    windows are measured against. Omitting it is the strict, pre-OMN-17864
    reading: time-based grace and layer-5 exclusions are inactive.
    """

    latest = dedup_latest(jobs, run_attempt=run_attempt)
    observed = _job_states(jobs, run_attempt=run_attempt)

    # (1) Default-deny sweep: fail completed refusals and wait for running rows.
    sweep_failures = sorted(
        {
            state.name
            for state in observed
            if state.name != self_name
            and state.name not in allowlist
            and state.status == "completed"
            and state.conclusion not in GOOD_CONCLUSIONS
        }
    )
    sweep_running = sorted(
        {
            state.name
            for state in observed
            if state.name != self_name
            and state.name not in gate_jobs
            and state.name not in allowlist
            and state.status != "completed"
        }
    )

    # (1b) Strict-success jobs (OMN-15222): unconditional ci.yml jobs whose
    #     SKIPPED/CANCELLED conclusion is anomalous un-enforcement and must fail
    #     closed. The GATE_JOBS completeness anchor accepts ``skipped``, so
    #     without this a skip would silently un-enforce the gate (mirrors
    #     omniclaude's OMN-14350 STRICT_SUCCESS_JOBS and the omnibase_infra
    #     STRICT_GATE_JOBS posture of the OMN-15214 canary).
    strict_success_failures = sorted(
        name
        for name in STRICT_SUCCESS_JOBS
        if (st := latest.get(name)) is not None
        and st.status == "completed"
        and st.conclusion != "success"
    )
    sweep_failures = sorted(set(sweep_failures) | set(strict_success_failures))

    # (2) Spec-required-validator anchor (OMN-14127 load-bearing): each covering
    #     job runs unconditionally in ci.yml, so it must be present + completed +
    #     strictly SUCCESS. A completed-but-not-success conclusion (SKIPPED /
    #     neutral / failure / cancelled) is a coverage FAILURE — a silently
    #     skipped spec-required validator must NOT green the gate. (failure /
    #     cancelled are also caught by the sweep; the net-new enforcement here is
    #     that SKIPPED does not pass for these jobs.)
    validator_not_success = sorted(
        job
        for job in required_validator_jobs
        if job in latest
        and latest[job].status == "completed"
        and latest[job].conclusion != "success"
    )
    validator_missing_or_pending = [
        job
        for job in required_validator_jobs
        if job not in latest or latest[job].status != "completed"
    ]

    # (3) Completeness anchor over the aggregate gates (present + completed).
    gate_missing_or_pending = [
        g
        for g in gate_jobs
        if (latest.get(g) is None or latest[g].status != "completed")
    ]

    # OMN-27895: CI Summary's own run is a newer, unfinished run of its own
    # workflow for the whole poll; it is never the replacement in flight.
    self_run_ids = frozenset(
        int(str(r.get("run_id") or 0)) or check_run_workflow_run_id(r) or 0
        for r in jobs
    ) - {0}
    live_runs = [r for r in workflow_runs or [] if r.get("id") not in self_run_ids]

    # (4) L4 EXPECTED_EXTERNAL_CONTEXTS: validators living in a DIFFERENT
    #     workflow file, resolved against commits/{sha}/check-runs rather than
    #     this run's job list. See EXPECTED_EXTERNAL_CONTEXTS docstring above.
    external_failures, external_missing_or_pending = evaluate_external(
        external_check_runs or [],
        expected=external_contexts,
        now=now,
        workflow_runs=live_runs,
    )
    external_provisional = provisional_external_verdicts(
        external_check_runs or [],
        expected=external_contexts,
        now=now,
        workflow_runs=live_runs,
    )

    # (5) OMN-17427: inspect every external context the earlier layers omit.
    if sweep_exclusions is None:
        sweep_exclusions = EXTERNAL_SWEEP_EXCLUSIONS
    exclusion_findings = validate_sweep_exclusions(sweep_exclusions)
    _active_exclusions, expired_exclusions = active_sweep_exclusions(
        sweep_exclusions, now=now
    )
    # OMN-24562 (run 45589797953): rows of the polling run's own workflow, from
    # any run, are judged from this run's own jobs (layers 1-3) and never held on
    # it: skipped rows of a cancelled draft-era run waited on this very run.
    # Unknown provenance exempts nothing.
    own_run_ids = set(self_run_ids)
    runs = workflow_runs or []
    own_wf = {w.get("workflow_id") for w in runs if w.get("id") in own_run_ids} - {None}
    own_run_ids |= {int(str(w["id"])) for w in runs if w.get("workflow_id") in own_wf}
    (
        ext_sweep_failures,
        ext_sweep_running,
        ext_sweep_names,
        ext_sweep_excluded,
        ext_sweep_provisional,
    ) = evaluate_external_sweep(
        external_check_runs,
        expected=external_contexts,
        in_run_names=frozenset(latest) | allowlist,
        self_name=self_name,
        exclusions=sweep_exclusions,
        events=check_run_event_index(workflow_runs),
        now=now,
        own_run_ids=frozenset(own_run_ids),
        workflow_runs=workflow_runs,
        self_run_ids=self_run_ids,
    )

    args = (
        latest,
        gate_jobs,
        required_validator_jobs,
        sweep_failures,
        validator_not_success,
        gate_missing_or_pending,
        validator_missing_or_pending,
        external_contexts,
        external_failures,
        external_missing_or_pending,
        external_provisional,
        ext_sweep_names,
        ext_sweep_failures,
        ext_sweep_running,
        ext_sweep_excluded,
        list(expired_exclusions),
        exclusion_findings,
        ext_sweep_provisional,
    )

    if (
        sweep_failures
        or validator_not_success
        or external_failures
        or ext_sweep_failures
        or exclusion_findings
    ):
        return EXIT_FAILURE, _report("FAILURE", *args, sweep_running=sweep_running)
    if (
        gate_missing_or_pending
        or validator_missing_or_pending
        or external_missing_or_pending
        or sweep_running
        or ext_sweep_running
        or ext_sweep_provisional
    ):
        return EXIT_PENDING, _report("PENDING", *args, sweep_running=sweep_running)
    return EXIT_SUCCESS, _report("SUCCESS", *args, sweep_running=sweep_running)


def _report(
    verdict: str,
    latest: dict[str, JobState],
    gate_jobs: tuple[str, ...],
    required_validator_jobs: tuple[str, ...],
    sweep_failures: list[str],
    validator_not_success: list[str],
    gate_missing_or_pending: list[str],
    validator_missing_or_pending: list[str],
    external_contexts: tuple[str, ...] = (),
    external_failures: list[str] | None = None,
    external_missing_or_pending: list[str] | None = None,
    external_provisional: list[str] | None = None,
    sweep_names: list[str] | None = None,
    sweep_external_failures: list[str] | None = None,
    sweep_in_flight: list[str] | None = None,
    sweep_excluded: list[str] | None = None,
    sweep_expired: list[str] | None = None,
    sweep_findings: list[str] | None = None,
    sweep_provisional: list[str] | None = None,
    *,
    sweep_running: list[str] | None = None,
) -> str:
    external_failures = external_failures or []
    external_missing_or_pending = external_missing_or_pending or []
    external_provisional = external_provisional or []
    lines = [f"CI Summary verdict: {verdict}", f"  jobs observed: {len(latest)}"]
    lines.append("  aggregate gates:")
    for g in gate_jobs:
        st = latest.get(g)
        lines.append(
            f"    - {g}: <absent>"
            if st is None
            else f"    - {g}: {st.status}/{st.conclusion}"
        )
    lines.append("  spec-required validators (must be completed + success):")
    for v in required_validator_jobs:
        st = latest.get(v)
        lines.append(
            f"    - {v}: <absent>"
            if st is None
            else f"    - {v}: {st.status}/{st.conclusion}"
        )
    if external_contexts:
        lines.append(
            "  L4 external contexts (other workflow files, must be completed + success):"
        )
        for name in external_contexts:
            if name in external_failures:
                lines.append(f"    - {name}: <present, not success>")
            elif name in external_missing_or_pending:
                lines.append(f"    - {name}: <absent or pending>")
            else:
                lines.append(f"    - {name}: success")
    # (rows, label); a row group prints only when non-empty. Sorted groups are
    # the sweep's own sets; the rest keep their evaluation order.
    for rows, label in (
        (sweep_failures, "default-deny sweep failures: "),
        (
            sweep_running,
            "default-deny sweep rows still running (PENDING, re-polled): ",
        ),
        (
            validator_not_success,
            "spec-required validators not success (skip/fail is a coverage gap): ",
        ),
        (gate_missing_or_pending, "gates missing/pending: "),
        (validator_missing_or_pending, "spec-required validators missing/pending: "),
        (external_failures, "L4 external contexts not success (coverage gap): "),
        (external_missing_or_pending, "L4 external contexts missing/pending: "),
        # Distinct from the line above on purpose: "pending because a red is
        # about to be replaced by an automatic re-run" and "pending because
        # nothing has started" are different diagnoses of a wedged PR.
        (
            external_provisional,
            "L4 external contexts awaiting an automatic replacement "
            "(cancelled, or failed or skipped inside the re-run window): ",
        ),
    ):
        if rows:
            lines.append("  " + label + ", ".join(rows))
    # OMN-17427: a clean sweep also reports how many names it judged.
    lines.append(
        "  external default-deny sweep: "
        f"{len(sweep_names or [])} unregistered context(s) judged"
    )
    for rows, label in (
        (
            sweep_external_failures,
            "external sweep failures (red, and named by NOTHING else): ",
        ),
        (sweep_excluded, "external sweep exclusions applied: "),
        (sweep_expired, "external sweep exclusions EXPIRED (no longer excluding): "),
        (
            sweep_provisional,
            "external sweep rows awaiting an automatic replacement (PENDING, re-polled): ",
        ),
        (sweep_in_flight, "external sweep rows still running (PENDING, re-polled): "),
    ):
        if rows:
            lines.append("  " + label + ", ".join(sorted(rows)))
    if sweep_findings:
        lines.append(
            "  external sweep exclusion registry REFUSED: " + "; ".join(sweep_findings)
        )
    return "\n".join(lines)


def _load_rows(
    path: str | None, key: str, *, tolerate_empty: bool
) -> list[dict[str, object]]:
    """Load a ``{key: [...]}`` endpoint object or a bare array; ``-`` reads stdin."""
    if path is None and tolerate_empty:
        return []
    if path is None or path == "-":
        raw = sys.stdin.read()
    else:
        with open(path, encoding="utf-8") as handle:
            raw = handle.read()
    if tolerate_empty and not raw.strip():
        return []
    data = json.loads(raw)
    rows = data.get(key, []) if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError(
            f"{key} payload must be a list or an object with a '{key}' array"
        )
    return rows


def _load_check_runs(path: str | None) -> list[dict[str, object]]:
    """Load L4/L5 external check-run rows (``commits/{sha}/check-runs`` shape)."""
    return _load_rows(path, "check_runs", tolerate_empty=True)


def _load_workflow_runs(path: str | None) -> list[dict[str, object]] | None:
    """Load the ``actions/runs?head_sha=`` list, or ``None`` when unusable.

    OMN-17427: missing or unreadable returns ``None``. Layer 4 then grants no
    producer hold, and layer 5 exempts no row on event provenance. Accepts the
    raw endpoint object (``{"workflow_runs": [...]}``) or a bare array.
    """
    if path is None:
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.loads(handle.read())
        data = data.get("workflow_runs") if isinstance(data, dict) else data
        if not isinstance(data, list):
            raise ValueError("not a run list")
    except (OSError, ValueError) as error:
        sys.stderr.write(
            f"workflow-runs file unusable ({error}); L4 producer hold and L5 event exemptions disabled\n"
        )
        return None
    return [run for run in data if isinstance(run, dict)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jobs-file",
        default="-",
        help="Path to the GitHub Actions jobs JSON (default: stdin). Accepts the "
        "raw endpoint object or a bare array of job objects.",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Print the verdict report and exit 0 regardless (diagnostics only).",
    )
    parser.add_argument(
        "--run-attempt",
        type=int,
        default=None,
        help="Evaluate only rows for this GitHub Actions run_attempt.",
    )
    parser.add_argument(
        "--external-check-runs-file",
        default=None,
        help="Path to the commits/{sha}/check-runs JSON for L4/L5 "
        "EXPECTED_EXTERNAL_CONTEXTS (default: none supplied -> treated as "
        "all-missing, i.e. PENDING until supplied).",
    )
    parser.add_argument(
        "--workflow-runs-file",
        default=None,
        help="Path to the actions/runs?head_sha=<sha> JSON (OMN-20522). Optional: "
        "when absent or unreadable a cancelled/failure/skipped L4 row is read "
        "exactly as before; when present it holds such a row pending while a "
        "newer run of the same producer workflow is not completed. Layer 5 "
        "also uses it to exempt known non-PR events; absent means sweep all.",
    )
    parser.add_argument(
        "--event-name",
        required=True,
        help="GitHub event name selecting the L4 external-context contract.",
    )
    args = parser.parse_args(argv)

    jobs = _load_rows(args.jobs_file, "jobs", tolerate_empty=False)
    external_check_runs = _load_check_runs(args.external_check_runs_file)
    workflow_runs = _load_workflow_runs(args.workflow_runs_file)
    try:
        external_contexts = external_contexts_for_event(args.event_name)
    except ValueError as error:
        parser.error(str(error))
        return EXIT_FAILURE
    code, report = evaluate(
        jobs,
        run_attempt=args.run_attempt,
        external_check_runs=external_check_runs,
        external_contexts=external_contexts,
        workflow_runs=workflow_runs,
        # OMN-17427: also supplies the layer-5 exclusion expiry clock.
        # The observation time the OMN-17864 / OMN-18355 windows are measured
        # against. It is the process's own wall clock and has NO CLI surface --
        # deliberately, because a caller-assertable time would let a long-dead
        # red be held provisional indefinitely, which is the one way these
        # windows could become a bypass.
        #
        # OMITTING IT SILENTLY DISABLES BOTH. `verdict_is_provisional` returns
        # False on `now is None` by design -- fail-closed, so a forgetful
        # caller enforces the old strict reading rather than waiting. That is
        # the right default and a terrible silent outcome: the first port of
        # this change into a sibling repository changed the gate module and not
        # its poller, and the gate shipped completely inert with every unit
        # test green.
        now=datetime.now(UTC),
    )
    selected = ", ".join(external_contexts) or "<none: no producer for this event>"
    print(f"L4 event/context contract: {args.event_name}: {selected}")  # noqa: T201
    print(report)  # noqa: T201 — CLI verdict report to stdout for the poll loop
    if args.report_only:
        return EXIT_SUCCESS
    return code


if __name__ == "__main__":
    raise SystemExit(main())
