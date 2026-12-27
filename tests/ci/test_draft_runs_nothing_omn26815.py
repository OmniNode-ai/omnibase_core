# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A draft pull request runs one quick failing check and nothing else (OMN-26815).

Ruling 2026-12-23T22:47:09Z: "You need to make sure that is the policy on all
repositories." This one file is the rule and its ratchet. A new workflow or job
that would run on a draft fails here. To copy it into a repository:

1. Copy this file and set ``REQUIRED_CHECK_NAMES`` to that repository's required
   contexts.
2. Make the required summary job run on a draft and give it this first step::

       - name: Refuse a draft
         id: draft-refusal
         if: github.event.pull_request.draft
         run: |
           echo "::error::This pull request is a draft. Mark it ready for review to run the tests."
           exit 1

3. Fix each finding of ``check``:

* a workflow that starts on ``pull_request`` or ``pull_request_target`` lists the
  types ``ready_for_review`` (marking ready runs it once on that head) and
  ``converted_to_draft`` (its concurrency group then cancels what is waiting);
* a ``push`` trigger names its branches or tags, or it runs on every push of
  a draft's branch;
* each of its jobs is skipped on a draft, by
  ``if: ${{ !github.event.pull_request.draft }}`` (joined to any condition it
  already has) or because it needs a job that is. A skipped job takes no runner.
  A ``push``, ``merge_group`` or scheduled run has no pull request, so the
  condition is true there;
* GitHub counts a skipped required check as passed, so a job that carries a
  required name takes another name on a draft (``draft_name``). The one context
  branch protection requires here is ``CI Summary``, which is never skipped;
* a required job keeps any condition it already had only where its manifest row
  records a skip as expected (``skip_semantics`` other than ``never``).

``CI Summary`` judges check runs on the head, so the skips a draft left there
are no verdict once a newer run of the same workflow has completed
(``drop_replaced_run_skips``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from scripts.ci.ci_summary_gate import (
    check_run_event_index,
    drop_replaced_run_skips,
    evaluate_external_sweep,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = (
    REPO_ROOT / "tests/unit/scripts/ci/fixtures/required_status_checks_snapshot.json"
)
DRAFT_CONDITION = "!github.event.pull_request.draft"
# The whole `if:` of a job whose only reason to skip is a draft.
DRAFT_IF = f"${{{{ {DRAFT_CONDITION} }}}}"
# The shared-token policy reads the word "secrets" inside a ``${{ }}`` expression
# as a secrets context, so this job cannot take a draft name. Branch protection
# does not list it and its manifest row records a skip as expected.
PLAIN_NAMED = frozenset({"Detect Secrets"})
REFUSAL_STEP_ID = "draft-refusal"
REFUSAL_STEP_IF = "github.event.pull_request.draft"
PULL_REQUEST_EVENTS = ("pull_request", "pull_request_target")
DEFAULT_TYPES = ("opened", "synchronize", "reopened")
NEEDED_TYPES = ("ready_for_review", "converted_to_draft")


def _manifest_rows() -> list[dict[str, object]]:
    text = (REPO_ROOT / ".github" / "required-checks.yaml").read_text(encoding="utf-8")
    return [
        row
        for row in yaml.safe_load(text)["gates"]
        if str(row.get("mode")) == "REQUIRED"
    ]


# Every context the manifest requires on dev or main.
REQUIRED_CHECK_NAMES = frozenset(str(row["name"]) for row in _manifest_rows())
# Required jobs whose manifest row already records a skip of their own.
SKIP_WAIVED_NAMES = frozenset(
    str(row["name"]) for row in _manifest_rows() if row.get("skip_semantics") != "never"
)

_DRAFT_NAME = re.compile(
    r"^\$\{\{ github\.event\.pull_request\.draft && '[^']*' \|\| '([^']*)' \}\}$"
)
# The status functions that let a job run although a job it needs was skipped.
_RUNS_PAST_A_SKIP = re.compile(r"\b(always|cancelled|failure)\(\)")


def without_draft(condition: str) -> str:
    """The expression a job had before the draft rule; the draft term must lead it."""
    expression = _expression(condition)
    if expression == DRAFT_CONDITION:
        return ""
    prefix = f"{DRAFT_CONDITION} && "
    assert expression.startswith(prefix), f"no leading draft term: {condition!r}"
    return expression.removeprefix(prefix)


def draft_name(name: str) -> str:
    return (
        f"${{{{ github.event.pull_request.draft && '{name} (draft, not run)' "
        f"|| '{name}' }}}}"
    )


def ready_name(name: str) -> str:
    """The check name a job reports when the pull request is not a draft."""
    match = _DRAFT_NAME.match(name)
    return match.group(1) if match else name


def _pairs(node: yaml.Node | None) -> dict[str, tuple[yaml.Node, yaml.Node]]:
    if not isinstance(node, yaml.MappingNode):
        return {}
    return {key.value: (key, value) for key, value in node.value}


def _text_of(pairs: dict[str, tuple[yaml.Node, yaml.Node]], key: str) -> str:
    found = pairs.get(key)
    if found and isinstance(found[1], yaml.ScalarNode):
        return str(found[1].value)
    return ""


def _expression(condition: str) -> str:
    condition = " ".join(condition.split())
    if condition.startswith("${{") and condition.endswith("}}"):
        condition = condition[3:-2].strip()
    return condition


def _conjuncts(expression: str) -> list[str]:
    """The top-level ``&&`` terms; empty when a top-level ``||`` joins them."""
    parts, depth, quoted, start = [], 0, False, 0
    for index, char in enumerate(expression):
        if char == "'":
            quoted = not quoted
        if quoted:
            continue
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth == 0 and expression[index : index + 2] == "||":
            return []
        if depth == 0 and expression[index : index + 2] == "&&":
            parts.append(expression[start:index].strip())
            start = index + 2
    parts.append(expression[start:].strip())
    return parts


@dataclass
class Job:
    job_id: str
    key: yaml.Node
    body: yaml.MappingNode
    fields: dict[str, tuple[yaml.Node, yaml.Node]]
    condition: str
    needs: tuple[str, ...]
    refuses: bool

    @property
    def name(self) -> str:
        return ready_name(_text_of(self.fields, "name")) or self.job_id


def _jobs(document: yaml.Node | None) -> dict[str, Job]:
    jobs: dict[str, Job] = {}
    for job_id, (key, body) in _pairs(
        _pairs(document).get("jobs", (None, None))[1]
    ).items():
        fields = _pairs(body)
        needs_node = fields.get("needs", (None, None))[1]
        if isinstance(needs_node, yaml.SequenceNode):
            needs = tuple(item.value for item in needs_node.value)
        else:
            needs = (needs_node.value,) if needs_node is not None else ()
        steps_node = fields.get("steps", (None, None))[1]
        steps = steps_node.value if isinstance(steps_node, yaml.SequenceNode) else []
        refuses = bool(steps) and (
            _text_of(_pairs(steps[0]), "id") == REFUSAL_STEP_ID
            and _expression(_text_of(_pairs(steps[0]), "if")) == REFUSAL_STEP_IF
        )
        condition = _expression(_text_of(fields, "if"))
        jobs[job_id] = Job(job_id, key, body, fields, condition, needs, refuses)
    return jobs


def _skipped_on_a_draft(job_id: str, jobs: dict[str, Job]) -> bool:
    job = jobs.get(job_id)
    if job is None or job.refuses:
        return False
    if DRAFT_CONDITION in _conjuncts(job.condition):
        return True
    return not _RUNS_PAST_A_SKIP.search(job.condition) and any(
        _skipped_on_a_draft(needed, jobs) for needed in job.needs
    )


def _pull_request_triggers(
    document: yaml.Node | None,
) -> list[tuple[str, yaml.Node, yaml.Node | None, list[str]]]:
    """``(event, key, value, types)`` for each pull request trigger to hold."""
    on = _pairs(document).get("on", (None, None))[1]
    if on is None:
        return []
    if not isinstance(on, yaml.MappingNode):
        names = on.value if isinstance(on, yaml.SequenceNode) else [on]
        return [
            (item.value, item, None, list(DEFAULT_TYPES))
            for item in names
            if item.value in PULL_REQUEST_EVENTS
        ]
    triggers = []
    for event, (key, value) in _pairs(on).items():
        if event not in PULL_REQUEST_EVENTS:
            continue
        declared = _pairs(value).get("types", (None, None))[1]
        if isinstance(declared, yaml.SequenceNode):
            types = [item.value for item in declared.value]
        elif declared is not None:
            types = [declared.value]
        else:
            types = list(DEFAULT_TYPES)
        # A closed pull request run is the merge's own, never a draft's.
        if types != ["closed"]:
            triggers.append((event, key, value, types))
    return triggers


def _workflows(root: Path) -> list[Path]:
    return sorted((root / ".github" / "workflows").glob("*.y*ml"))


def _compose(path: Path) -> yaml.Node | None:
    return yaml.compose(path.read_text(encoding="utf-8"), Loader=yaml.SafeLoader)


def _push_on_every_branch(document: yaml.Node | None) -> bool:
    """A push trigger with no branch or tag filter runs on a draft's own pushes."""
    on = _pairs(document).get("on", (None, None))[1]
    if on is None:
        return False
    if not isinstance(on, yaml.MappingNode):
        names = on.value if isinstance(on, yaml.SequenceNode) else [on]
        return any(item.value == "push" for item in names)
    push = _pairs(on).get("push")
    return push is not None and not {"branches", "tags"} & set(_pairs(push[1]))


def check(
    root: Path,
    required: frozenset[str] = REQUIRED_CHECK_NAMES,
    waived: frozenset[str] = SKIP_WAIVED_NAMES,
) -> list[str]:
    findings: list[str] = []
    refusing = 0
    for path in _workflows(root):
        document = _compose(path)
        jobs = _jobs(document)
        refusing += sum(job.refuses for job in jobs.values())
        if _push_on_every_branch(document):
            findings.append(f"{path.name}: push names no branch, so a draft runs it")
        triggers = _pull_request_triggers(document)
        if not triggers:
            continue
        for event, _, _, types in triggers:
            findings += [
                f"{path.name}: {event} types lack {needed}"
                for needed in NEEDED_TYPES
                if needed not in types
            ]
        for job_id, job in jobs.items():
            where = f"{path.name}: job {job_id}"
            if job.refuses:
                if job.needs and "always()" not in job.condition:
                    findings.append(f"{where} refuses drafts but can itself be skipped")
                continue
            if not _skipped_on_a_draft(job_id, jobs):
                findings.append(f"{where} runs on a draft")
            if job.name not in required:
                continue
            expected = job.name if job.name in PLAIN_NAMED else draft_name(job.name)
            if _text_of(job.fields, "name") != expected:
                findings.append(
                    f"{where}: a skipped draft run would report the required name "
                    f"'{job.name}', which GitHub counts as passed"
                )
            if job.name in waived:
                continue
            others = [t for t in _conjuncts(job.condition) if t != DRAFT_CONDITION]
            if others not in ([], [""], ["always()"]) or (
                job.needs and "always()" not in others
            ):
                findings.append(
                    f"{where}: required job '{job.name}' can be skipped for a reason "
                    "other than a draft"
                )
    if refusing != 1:
        findings.append(
            f"exactly one job must hold the {REFUSAL_STEP_ID} step; found {refusing}"
        )
    return findings


# --- the ratchet -------------------------------------------------------------

GATE = """\
name: CI
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review, converted_to_draft]
jobs:
  summary:
    name: CI Summary
    runs-on: fleet
    steps:
      - id: draft-refusal
        if: github.event.pull_request.draft
        run: exit 1
"""


def _repo(tmp_path: Path, **workflows: str) -> Path:
    directory = tmp_path / ".github" / "workflows"
    directory.mkdir(parents=True)
    for name, body in {"ci": GATE, **workflows}.items():
        (directory / f"{name}.yml").write_text(body, encoding="utf-8")
    return tmp_path


def _findings(root: Path) -> str:
    return "\n".join(check(root))


def test_this_repository_follows_the_rule() -> None:
    assert check(REPO_ROOT) == []


@pytest.mark.parametrize(
    "reusable", ["required-check-skip-guard-reusable", "advisory-job-gate-reusable"]
)
def test_the_gates_that_read_job_names_know_the_draft_rule(reusable: str) -> None:
    """omniclaude 85ea76c8f, tagged 2026-12-24T13:04:23Z, reads the ready name."""
    pins = [
        pin
        for path in _workflows(REPO_ROOT)
        for pin in re.findall(
            rf"uses: \S+/{reusable}\.yml@dev-(\d{{14}})-[0-9a-f]{{12}}",
            path.read_text(encoding="utf-8"),
        )
    ]
    assert pins
    assert min(pins) >= "20261224130423"


def test_a_plain_named_job_is_not_a_branch_protection_context() -> None:
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert not PLAIN_NAMED & set(snapshot["contexts"])


def test_a_new_pull_request_workflow_without_the_rule_is_refused(
    tmp_path: Path,
) -> None:
    root = _repo(
        tmp_path,
        new="on:\n  pull_request: {}\njobs:\n  lint:\n    runs-on: fleet\n",
    )
    findings = _findings(root)
    assert "new.yml: pull_request types lack ready_for_review" in findings
    assert "new.yml: pull_request types lack converted_to_draft" in findings
    assert "new.yml: job lint runs on a draft" in findings


def test_a_push_trigger_that_names_no_branch_is_refused(tmp_path: Path) -> None:
    body = "on:\n  push:\njobs:\n  lint:\n    runs-on: fleet\n"
    root = _repo(tmp_path, new=body)
    assert check(root) == ["new.yml: push names no branch, so a draft runs it"]
    named = body.replace("  push:\n", "  push:\n    branches: [main]\n")
    (root / ".github/workflows/new.yml").write_text(named, encoding="utf-8")
    assert check(root) == []


def test_a_job_skipped_with_its_dependency_needs_no_line_of_its_own(
    tmp_path: Path,
) -> None:
    body = (
        "on:\n  pull_request:\n"
        "    types: [opened, ready_for_review, converted_to_draft]\n"
        "jobs:\n"
        f"  first:\n    if: ${{{{ {DRAFT_CONDITION} }}}}\n    runs-on: fleet\n"
        "  second:\n    needs: first\n    if: needs.first.outputs.x == 'y'\n"
        "    runs-on: fleet\n"
        "  third:\n    needs: first\n    if: always()\n    runs-on: fleet\n"
    )
    findings = check(_repo(tmp_path, new=body))
    assert findings == ["new.yml: job third runs on a draft"]


@pytest.mark.parametrize(
    "condition",
    [
        f"{DRAFT_CONDITION} || github.event_name == 'push'",
        f"always() && ({DRAFT_CONDITION} || true)",
    ],
)
def test_a_draft_condition_that_does_not_hold_the_job_is_refused(
    tmp_path: Path, condition: str
) -> None:
    body = (
        "on:\n  pull_request:\n"
        "    types: [opened, ready_for_review, converted_to_draft]\n"
        f"jobs:\n  lint:\n    if: >-\n      ${{{{ {condition} }}}}\n"
        "    runs-on: fleet\n"
    )
    assert check(_repo(tmp_path, new=body)) == ["new.yml: job lint runs on a draft"]


def test_a_required_check_never_reports_its_own_name_from_a_draft(
    tmp_path: Path,
) -> None:
    body = (
        "on:\n  pull_request:\n"
        "    types: [opened, ready_for_review, converted_to_draft]\n"
        f"jobs:\n  crlf-gate:\n    name: CRLF Gate\n"
        f"    if: ${{{{ {DRAFT_CONDITION} }}}}\n    runs-on: fleet\n"
    )
    root = _repo(tmp_path, new=body)
    required = frozenset({"CI Summary", "CRLF Gate"})
    assert any(
        "a skipped draft run would report the required name" in finding
        for finding in check(root, required)
    )
    named = body.replace("name: CRLF Gate", f"name: {draft_name('CRLF Gate')}")
    (root / ".github/workflows/new.yml").write_text(named, encoding="utf-8")
    assert check(root, required) == []


def test_the_skip_count_ratchet_is_held_as_a_required_name() -> None:
    """Required on dev; a manifest without its row lets a draft report it passed."""
    assert "Skip Count Ratchet (OMN-18776)" in REQUIRED_CHECK_NAMES


def test_the_ready_name_of_a_draft_named_job_is_the_plain_context() -> None:
    expression = (
        "${{ github.event.pull_request.draft && 'CRLF Gate (draft, not run)' "
        "|| 'CRLF Gate' }}"
    )
    assert ready_name(expression) == "CRLF Gate"
    assert ready_name("Plain") == "Plain"


def test_a_repository_without_a_refusing_job_is_refused(tmp_path: Path) -> None:
    directory = tmp_path / ".github" / "workflows"
    directory.mkdir(parents=True)
    assert check(tmp_path) == [
        "exactly one job must hold the draft-refusal step; found 0"
    ]


def test_no_required_context_is_reported_by_a_draft_run() -> None:
    """A skipped job posts its literal name; none may be a required context."""
    for path in _workflows(REPO_ROOT):
        document = _compose(path)
        if not _pull_request_triggers(document):
            continue
        for job_id, job in _jobs(document).items():
            if job.refuses:
                continue
            reported = _text_of(job.fields, "name") or job_id
            assert reported not in REQUIRED_CHECK_NAMES - PLAIN_NAMED, (
                path.name,
                job_id,
            )


_OLD_RUN, _NEW_RUN = 100, 200


def _run(
    run_id: int, workflow_id: int = 7, status: str = "completed"
) -> dict[str, object]:
    return {
        "id": run_id,
        "workflow_id": workflow_id,
        "event": "pull_request",
        "head_sha": "head",
        "status": status,
        "created_at": f"2026-12-23T10:00:{run_id // 100:02d}Z",
    }


def _row(run_id: int, conclusion: str, name: str = "lint") -> dict[str, object]:
    return {
        "name": name,
        "head_sha": "head",
        "status": "completed",
        "conclusion": conclusion,
        "details_url": f"https://github.com/o/r/actions/runs/{run_id}/job/{run_id}",
    }


def test_a_skip_left_by_an_older_run_is_no_verdict() -> None:
    draft_skip = _row(_OLD_RUN, "skipped", "call-reject-skip-token")
    ready = _row(_NEW_RUN, "success", "call-reject-skip-token / scan")
    runs = [_run(_OLD_RUN), _run(_NEW_RUN)]
    assert drop_replaced_run_skips([draft_skip, ready], runs) == [ready]


@pytest.mark.parametrize(
    "runs",
    [
        None,
        [_run(_OLD_RUN)],
        [_run(_OLD_RUN), _run(_NEW_RUN, workflow_id=8)],
        [_run(_OLD_RUN), _run(_NEW_RUN, status="in_progress")],
    ],
    ids=["unread", "no-newer-run", "other-workflow", "newer-unfinished"],
)
def test_a_skip_stays_a_verdict_without_a_completed_newer_run(
    runs: list[dict[str, object]] | None,
) -> None:
    rows = [_row(_OLD_RUN, "skipped")]
    assert drop_replaced_run_skips(rows, runs) == rows


def test_only_skips_are_replaced() -> None:
    runs = [_run(_OLD_RUN), _run(_NEW_RUN)]
    rows = [_row(_OLD_RUN, "failure"), _row(_NEW_RUN, "skipped")]
    assert drop_replaced_run_skips(rows, runs) == rows


def test_the_gate_reads_a_draft_leftover_as_no_verdict() -> None:
    rows = [_row(_OLD_RUN, "skipped", "lint (draft, not run)")]
    runs = [_run(_OLD_RUN), _run(_NEW_RUN)]
    failures = evaluate_external_sweep(
        rows,
        expected=(),
        in_run_names=frozenset(),
        self_name="CI Summary",
        exclusions={},
        events=check_run_event_index(runs),
        now=None,
        workflow_runs=runs,
    )[0]
    assert not [f for f in failures if "draft, not run" in f]
