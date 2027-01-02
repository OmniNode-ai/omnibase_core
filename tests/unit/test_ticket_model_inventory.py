# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Inventory and ratchet for the ticket, definition-of-done and completion models.

OMN-22969. The ticket model, the DoD item models and the completion predicate
are listed here from a scan of ``src/omnibase_core``. A second ``ModelTicketContract``
definition, or any path the scan finds that this inventory does not list, fails.

The scan discovers model classes by name pattern (``Ticket`` or a DoD item) and
``is_done`` methods by definition, not from this inventory, so a class or a
completion method nobody listed is found. Every discovered class is either a
ticket model or a DoD item model (``INVENTORY_CLASSES``) or is named as neither
(``EXCLUDED_CLASSES``); every ``is_done`` is either a ticket completion that
returns ``is_ticket_complete`` (``INVENTORY_COMPLETION_CALLERS``) or is named as
another policy (``OTHER_IS_DONE``).

Ticket creation and closure paths are listed with their model and predicate. The
paths in ``src/omnibase_core``, ``scripts/`` and ``.github/`` are scanned
(``CORE_PATHS``: Python by syntax tree, shell and YAML line by line). The
paths in other repositories (``EXTERNAL_PATHS``) cannot be scanned from here: they
are a reading of each default branch at the revision named beside ``EXTERNAL_REPOSITORIES``,
and no test in this file notices a path added there afterwards. A path whose
predicate is not one of ``CANONICAL_PREDICATES`` for its kind is flagged obsolete.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import yaml

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "omnibase_core"

CANONICAL_TICKET_MODEL = "ModelTicketContract"
CANONICAL_TICKET_MODEL_PATH = "models/ticket/model_ticket_contract.py"
COMPLETION_PREDICATE_PATH = "models/ticket/model_ticket_completion_predicate.py"

# A class whose name carries ``Ticket`` or is a DoD item is a candidate; the
# scan does not take its names from the inventory below.
TICKET_MODEL_PATTERN = re.compile(r"^Model\w*(Ticket|Do[dD]\w*Item)")

# Every class the scan treats as a ticket model or a DoD item model: path -> role.
# ``flagged`` rows are known second definitions or duplicates awaiting their
# cross-repo migration; the scan lists them and the ratchet pins them.
INVENTORY_CLASSES: dict[tuple[str, str], str] = {
    (
        "models/ticket/model_ticket_contract.py",
        "ModelTicketContract",
    ): "canonical ticket model",
    (
        "models/ticket/model_ticket_workflow_state.py",
        "ModelTicketWorkflowState",
    ): "workflow FSM state, distinct from the contract",
    (
        "models/ticket/model_ticket_business_brief.py",
        "ModelTicketBusinessBrief",
    ): "the five-heading business brief embedded in the canonical ticket model",
    (
        "models/ticket/model_ticket_standard_form_fields.py",
        "ModelTicketStandardFormFields",
    ): "the schema 1.1.0 fields the canonical ticket model inherits",
    (
        "models/ticket/model_ticket_draft.py",
        "ModelTicketDraft",
    ): "the canonical ticket model before the tracker assigns an id (from_draft)",
    (
        "models/ticket/model_contract_dod_item.py",
        "ModelContractDodItem",
    ): "DoD item embedded in the canonical ticket model",
    (
        "models/contracts/ticket/model_dod_evidence_item.py",
        "ModelDodEvidenceItem",
    ): "FLAGGED duplicate DoD item: receipt-gate path, migrates to ModelContractDodItem",
    (
        "models/plan/model_dod_item.py",
        "ModelDoDItem",
    ): "FLAGGED duplicate DoD item: flat plan success criterion",
}
# Classes the name pattern finds that are neither a ticket model nor a DoD item model.
EXCLUDED_CLASSES: dict[tuple[str, str], str] = {
    (
        "models/epic/model_epic_ticket_status.py",
        "ModelEpicTicketStatus",
    ): "status of one ticket within an epic execution",
    (
        "models/ticket_creation/model_ticket_creation_check_result.py",
        "ModelTicketCreationCheckResult",
    ): "result of the ticket-creation gate",
    (
        "models/ticket_creation/model_ticket_creation_finding.py",
        "ModelTicketCreationFinding",
    ): "one refusal of the ticket-creation gate",
    (
        "models/ticket_creation/model_ticket_creation_document.py",
        "ModelTicketCreationDocument",
    ): "payload the ticket-creation gate checks",
    (
        "models/plan/model_plan_ticket_link.py",
        "ModelPlanTicketLink",
    ): "link from a plan entry to a ticket",
    (
        "models/governance/model_dod_sweep_ticket_result.py",
        "ModelDodSweepTicketResult",
    ): "DoD sweep result for one ticket",
    (
        "models/ticket/model_ticket_context_bundle.py",
        "ModelTicketContextBundle",
    ): "context bundle assembled for a ticket",
    (
        "models/demo/model_validate/model_support_ticket.py",
        "ModelSupportTicket",
    ): "customer support ticket demo input",
    (
        "models/scope/model_ticket_filter.py",
        "ModelTicketFilter",
    ): "predicate filter over tickets",
    (
        "models/nodes/sprint_roll/model_sprint_ticket.py",
        "ModelSprintTicket",
    ): "placement facts of a ticket for sprint roll",
}
# Every ``is_done`` in a ticket model: (path, class), each must return the one predicate.
INVENTORY_COMPLETION_CALLERS: frozenset[tuple[str, str]] = frozenset(
    {
        ("models/ticket/model_ticket_contract.py", "ModelTicketContract"),
        ("models/ticket/model_ticket_workflow_state.py", "ModelTicketWorkflowState"),
    }
)
# Every other ``is_done`` in core: not a ticket completion, so not the shared policy.
OTHER_IS_DONE: dict[tuple[str, str], str] = {
    (
        "models/plan/model_plan_contract.py",
        "ModelPlanContract",
    ): "plan lifecycle terminal state",
    (
        "models/governance/model_dod_eval_verdict.py",
        "ModelDodEvalVerdict",
    ): "DoD verification verdict outcome",
}


# One creation or closure path: (repository, file, kind) -> (model, predicate).
# ``kind`` is "create", "close" or "field_write" (updates an issue, neither of those).
TicketPaths = dict[tuple[str, str, str], tuple[str, str]]

CANONICAL_PREDICATES: dict[str, frozenset[str]] = {
    "create": frozenset({"check_ticket_creation", "ModelTicketContract validation"}),
    "close": frozenset({"evaluate_done_write_receipt", "is_ticket_complete"}),
}

CORE_PATHS: TicketPaths = {
    ("omnibase_core", "models/ticket/model_ticket_contract.py", "create"): (
        "ModelTicketDraft -> ModelTicketContract",
        "ModelTicketContract validation",
    ),
    ("omnibase_core", "validation/checker_ticket_creation.py", "create"): (
        "ModelTicketCreationDocument",
        "check_ticket_creation",
    ),
    ("omnibase_core", "models/ticket/model_ticket_contract.py", "close"): (
        "ModelTicketContract",
        "is_ticket_complete",
    ),
    ("omnibase_core", "models/ticket/model_ticket_workflow_state.py", "close"): (
        "ModelTicketWorkflowState",
        "is_ticket_complete",
    ),
    (
        "omnibase_core",
        "nodes/node_done_write_receipt_gate_compute/handler_done_write_receipt_gate.py",
        "close",
    ): ("ModelDoneWriteReceiptRequest", "evaluate_done_write_receipt"),
    (
        "omnibase_core",
        "nodes/node_sprint_roll_apply_effect/runtime_sprint_roll_apply.py",
        "field_write",
    ): ("ModelSprintRollWrite", "none: project, milestone and due date"),
    ("omnibase_core", "workflows/todo-audit-on-merge.yml", "create"): (
        "raw GraphQL input",
        "none",
    ),
}

# The other repositories' rows were read on 2027-01-01 at these revisions:
# omnimarket 2b771e32ad39, omnibase_infra aff92c066157, omniclaude 2127ff446270,
# omnidash 0ad865276901, omniintelligence f4b6489cd186, omnimemory 845a58be78f9,
# omnibase_spi a698d75012e6.
EXTERNAL_REPOSITORIES: frozenset[str] = frozenset(
    {
        "omnimarket",
        "omnibase_infra",
        "omniclaude",
        "omnidash",
        "omniintelligence",
        "omnimemory",
        "omnibase_spi",
    }
)
_TODO_AUDIT = ".github/workflows/todo-audit-on-merge.yml"

_MARKET = "src/omnimarket/nodes/"
_INFRA = "src/omnibase_infra/"
_HOOKS = "plugins/onex/"

EXTERNAL_PATHS: TicketPaths = {
    **{
        (repo, _TODO_AUDIT, "create"): ("raw GraphQL input", "none")
        for repo in EXTERNAL_REPOSITORIES
    },
    (
        "omnimarket",
        _MARKET + "node_create_ticket/handlers/handler_create_ticket.py",
        "create",
    ): ("ModelTicketContract", "check_ticket_creation"),
    (
        "omnimarket",
        _MARKET
        + "node_repo_health_repair_effect/handlers/handler_repo_health_repair.py",
        "create",
    ): ("raw GraphQL input", "none"),
    (
        "omnimarket",
        _MARKET + "node_morning_ground_state_orchestrator/tools/linear_tools.py",
        "create",
    ): ("ModelIssueCreateInput", "none"),
    (
        "omnimarket",
        _MARKET + "node_morning_ground_state_orchestrator/tools/linear_tools.py",
        "close",
    ): ("ModelIssueStateInput", "none"),
    (
        "omnimarket",
        _MARKET + "node_linear_triage/handlers/handler_linear_triage.py",
        "close",
    ): ("ModelDoneWriteReceiptRequest", "evaluate_done_write_receipt"),
    (
        "omnimarket",
        _MARKET
        + "node_linear_ticket_write_effect/handlers/handler_linear_ticket_write.py",
        "close",
    ): ("ModelDoneWriteReceiptRequest", "evaluate_done_write_receipt"),
    (
        "omnibase_infra",
        _INFRA + "adapters/project_tracker/linear_graphql_project_tracker_adapter.py",
        "create",
    ): ("raw GraphQL input", "none"),
    (
        "omnibase_infra",
        _INFRA + "adapters/project_tracker/linear_graphql_project_tracker_adapter.py",
        "close",
    ): ("ModelDoneWriteReceiptRequest", "evaluate_done_write_receipt"),
    (
        "omnibase_infra",
        _INFRA + "adapters/ticket/adapter_ticket_service_linear.py",
        "close",
    ): ("ModelDoneWriteReceiptRequest", "evaluate_done_write_receipt"),
    (
        "omnibase_infra",
        _INFRA + "nodes/node_evidence_autoclose_sweep_effect/handlers/"
        "handler_evidence_autoclose_sweep.py",
        "close",
    ): ("ModelDoneWriteReceiptRequest", "evaluate_done_write_receipt"),
    (
        "omnibase_infra",
        _INFRA + "nodes/node_sync_revert_watchdog_effect/handlers/"
        "handler_sync_revert_watchdog.py",
        "close",
    ): ("ModelDoneWriteReceiptRequest", "evaluate_done_write_receipt"),
    (
        "omnibase_infra",
        _INFRA + "handlers/handler_linear_db_error_reporter.py",
        "create",
    ): ("raw GraphQL input", "none"),
    (
        "omnibase_infra",
        _INFRA + "nodes/node_merge_gate_effect/handlers/handler_upsert_merge_gate.py",
        "create",
    ): ("raw GraphQL input", "none"),
    ("omnibase_infra", _INFRA + "services/post_merge/consumer.py", "create"): (
        "raw GraphQL input",
        "none",
    ),
    ("omniclaude", _HOOKS + "skills/env_sync_alert/_lib/check.py", "create"): (
        "raw GraphQL input",
        "none",
    ),
    ("omniclaude", "scripts/lib/file-stall-tickets.sh", "create"): (
        "raw GraphQL input",
        "none",
    ),
    (
        "omniclaude",
        "src/omniclaude/nodes/node_linear_effect/handlers/handler_linear_ticketing.py",
        "close",
    ): ("raw GraphQL input", "done_flip_guard hook"),
    # An agent's Linear MCP save_issue call, judged by omniclaude hooks.
    ("omniclaude", _HOOKS + "hooks/hooks.json", "create"): (
        "save_issue payload",
        "ticket creation hook",
    ),
    ("omniclaude", _HOOKS + "hooks/lib/done_flip_guard.py", "close"): (
        "save_issue payload",
        "done_flip_guard hook",
    ),
}

# A mutation text in a non-docstring string, or a definition of one of these
# names, makes a file a creation, closure or issue-writing path.
MUTATION_MARKERS: dict[str, str] = {"issueCreate(": "create", "issueUpdate(": "write"}
DEFINITION_MARKERS: dict[str, str] = {
    "from_draft": "create",
    "check_ticket_creation": "create",
    "evaluate_done_write_receipt": "close",
    "is_ticket_complete": "predicate",
}


def _docstring_ids(tree: ast.Module) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            continue
        first = node.body[0] if node.body else None
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            found.add(id(first.value))
    return found


def scan_paths(root: Path) -> set[tuple[str, str]]:
    """Return (relative path, marker kind) for every ticket path marker under ``root``."""
    found: set[tuple[str, str]] = set()
    for path in sorted(root.rglob("*")):
        # A validator's own contract names the token it refuses; it is not a path.
        if path.name.endswith(".validation.yaml"):
            continue
        if path.suffix not in {".sh", ".yml", ".yaml"}:
            continue
        rel = path.relative_to(root).as_posix()
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.lstrip().startswith("#"):
                found.update(
                    (rel, kind)
                    for marker, kind in MUTATION_MARKERS.items()
                    if marker in line
                )
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(root).as_posix()
        docstrings = _docstring_ids(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in DEFINITION_MARKERS:
                    found.add((rel, DEFINITION_MARKERS[node.name]))
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
            ):
                found.update(
                    (rel, kind)
                    for marker, kind in MUTATION_MARKERS.items()
                    if marker in node.value
                )
    return found


def path_problems(found: set[tuple[str, str]], listed: TicketPaths) -> list[str]:
    """List every scanned marker the inventory lacks, and every row nothing backs."""
    # "predicate" is the shared policy itself, not a path; is_done rows are held
    # by ``completion_problems``.
    expected = {
        (rel, "write" if kind == "field_write" else kind)
        for (_, rel, kind), (_, predicate) in listed.items()
        if predicate != "is_ticket_complete"
    }
    scanned = {(rel, kind) for rel, kind in found if kind != "predicate"}
    problems = [f"unlisted {kind} path: {rel}" for rel, kind in scanned - expected]
    problems += [f"stale {kind} path: {rel}" for rel, kind in expected - scanned]
    return sorted(problems)


def obsolete_paths(listed: TicketPaths) -> list[str]:
    """List every creation or closure path that does not use a canonical predicate."""
    return sorted(
        f"{repo}:{rel}:{kind}"
        for (repo, rel, kind), (_, predicate) in listed.items()
        if kind in CANONICAL_PREDICATES and predicate not in CANONICAL_PREDICATES[kind]
    )


def scan_classes(root: Path) -> dict[tuple[str, str], int]:
    """Return (relative path, class name) -> count for every class the pattern finds."""
    found: dict[tuple[str, str], int] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and TICKET_MODEL_PATTERN.match(node.name):
                found[(rel, node.name)] = found.get((rel, node.name), 0) + 1
    return found


def second_definitions(found: dict[tuple[str, str], int]) -> list[str]:
    """List every ModelTicketContract definition other than the canonical one."""
    return sorted(
        f"{rel}:{name}"
        for (rel, name) in found
        if name == CANONICAL_TICKET_MODEL and rel != CANONICAL_TICKET_MODEL_PATH
    )


def _returns_shared_predicate(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True when the body, past its docstring, is only ``return is_ticket_complete(...)``."""
    body = list(func.body)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    value = body[0].value
    return (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id == "is_ticket_complete"
    )


def scan_is_done(root: Path) -> dict[tuple[str, str], list[bool]]:
    """Return (relative path, class name) -> one flag per ``is_done`` definition.

    The flag says whether that definition returns ``is_ticket_complete`` and
    nothing else. Every ``is_done`` is found, whether or not it mentions the
    predicate; a module-level one has the empty class name.
    """
    found: dict[tuple[str, str], list[bool]] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(root).as_posix()
        scopes: list[tuple[str, ast.AST]] = [("", tree)]
        scopes.extend(
            (node.name, node)
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
        )
        for class_name, scope in scopes:
            for node in ast.iter_child_nodes(scope):
                if (
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == "is_done"
                ):
                    found.setdefault((rel, class_name), []).append(
                        _returns_shared_predicate(node)
                    )
    return found


def completion_problems(found: dict[tuple[str, str], list[bool]]) -> list[str]:
    """List every ``is_done`` that is unlisted, duplicated or not the shared policy."""
    listed = INVENTORY_COMPLETION_CALLERS | set(OTHER_IS_DONE)
    problems = [
        f"unlisted is_done: {rel}:{cls}" for (rel, cls) in sorted(set(found) - listed)
    ]
    problems += [
        f"stale is_done entry: {rel}:{cls}"
        for (rel, cls) in sorted(listed - set(found))
    ]
    problems += [
        f"{len(flags)} is_done definitions: {rel}:{cls}"
        for (rel, cls), flags in sorted(found.items())
        if len(flags) != 1
    ]
    problems += [
        f"is_done does not return is_ticket_complete: {rel}:{cls}"
        for (rel, cls) in sorted(INVENTORY_COMPLETION_CALLERS & set(found))
        if found[(rel, cls)] != [True]
    ]
    return problems


@pytest.mark.unit
def test_every_path_listed() -> None:
    """Every ticket model class the scan finds is in the inventory, and back."""
    found = scan_classes(SRC_ROOT)
    listed = set(INVENTORY_CLASSES) | set(EXCLUDED_CLASSES)
    assert not set(INVENTORY_CLASSES) & set(EXCLUDED_CLASSES)
    assert set(found) == listed, (
        f"unlisted: {sorted(set(found) - listed)}; stale: {sorted(listed - set(found))}"
    )
    assert all(count == 1 for count in found.values())
    assert (SRC_ROOT / COMPLETION_PREDICATE_PATH).is_file()


@pytest.mark.unit
def test_every_path_listed_for_creation_and_closure() -> None:
    """Every creation or closure path the scan finds in core is listed."""
    repo_root = SRC_ROOT.parents[1]
    found = (
        scan_paths(SRC_ROOT)
        | scan_paths(repo_root / "scripts")
        | scan_paths(repo_root / ".github")
    )
    assert path_problems(found, CORE_PATHS) == []
    closers = {
        (rel, "")
        for (_, rel, kind), (_, predicate) in CORE_PATHS.items()
        if kind == "close" and predicate == "is_ticket_complete"
    }
    assert closers == {(rel, "") for rel, _ in INVENTORY_COMPLETION_CALLERS}
    assert obsolete_paths(CORE_PATHS) == [
        "omnibase_core:workflows/todo-audit-on-merge.yml:create"
    ]


@pytest.mark.unit
def test_every_path_listed_flags_obsolete_paths_in_other_repositories() -> None:
    """A path outside the canonical predicates is flagged; a canonical one is not."""
    flagged = obsolete_paths(EXTERNAL_PATHS)
    market = "omnimarket:" + _MARKET
    assert (
        market + "node_repo_health_repair_effect/handlers/"
        "handler_repo_health_repair.py:create"
    ) in flagged
    assert (
        market + "node_create_ticket/handlers/handler_create_ticket.py:create"
    ) not in flagged
    assert len(flagged) == sum(
        predicate not in CANONICAL_PREDICATES[kind]
        for (_, _, kind), (_, predicate) in EXTERNAL_PATHS.items()
    )
    assert {repo for repo, _, _ in EXTERNAL_PATHS} == EXTERNAL_REPOSITORIES


@pytest.mark.unit
@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ('CREATE = "mutation { issueCreate(input: $i) { success } }"\n', "create"),
        ('CLOSE = "mutation { issueUpdate(id: $i) { success } }"\n', "write"),
        ("def evaluate_done_write_receipt() -> None: ...\n", "close"),
        ("def from_draft() -> None: ...\n", "create"),
    ],
)
def test_every_path_listed_fails_on_a_planted_path(
    tmp_path: Path, source: str, kind: str
) -> None:
    """A new path no row lists is reported; the same words in a docstring are not."""
    _write(tmp_path, "nodes/node_other/handler.py", source)
    _write(tmp_path, "nodes/node_other/notes.py", '"""issueCreate( in prose."""\n')

    problems = path_problems(scan_paths(tmp_path), {})

    assert problems == [f"unlisted {kind} path: nodes/node_other/handler.py"]


@pytest.mark.unit
def test_every_path_listed_fails_on_a_planted_workflow(tmp_path: Path) -> None:
    """A direct create in a workflow or shell script is reported; a comment is not."""
    mutation = "mutation { issueCreate(input: $i) { success } }"
    _write(tmp_path, "workflows/other.yml", f"run: |\n  curl -d '{mutation}'\n")
    _write(tmp_path, "notes.sh", f"# {mutation}\n")

    problems = path_problems(scan_paths(tmp_path), {})

    assert problems == ["unlisted create path: workflows/other.yml"]


@pytest.mark.unit
def test_every_path_listed_fails_on_a_stale_row() -> None:
    """A row whose path is gone is reported."""
    listed: TicketPaths = {("omnibase_core", "gone.py", "create"): ("M", "none")}

    assert path_problems(set(), listed) == ["stale create path: gone.py"]
    assert obsolete_paths(listed) == ["omnibase_core:gone.py:create"]


@pytest.mark.unit
def test_completion_predicate_is_one_function() -> None:
    """Every is_done is listed, and both ticket models only return is_ticket_complete."""
    assert completion_problems(scan_is_done(SRC_ROOT)) == []
    defs = [
        p
        for p in SRC_ROOT.rglob("*.py")
        if "def is_ticket_complete(" in p.read_text(encoding="utf-8")
    ]
    assert [p.relative_to(SRC_ROOT).as_posix() for p in defs] == [
        COMPLETION_PREDICATE_PATH
    ]


@pytest.mark.unit
def test_no_second_definition_in_tree() -> None:
    """The real tree has exactly one ModelTicketContract, at the canonical path."""
    found = scan_classes(SRC_ROOT)
    assert second_definitions(found) == []
    assert (CANONICAL_TICKET_MODEL_PATH, CANONICAL_TICKET_MODEL) in found


@pytest.mark.unit
def test_only_one_ticket_contract_model() -> None:
    """ModelTicketContract is the only ticket contract model in the tree (OMN-23780).

    The inventory lists no other ticket *contract* class, and the scan of the
    real tree finds exactly the canonical one.
    """
    canonical = [f"{CANONICAL_TICKET_MODEL_PATH}:{CANONICAL_TICKET_MODEL}"]
    listed = sorted(
        f"{rel}:{name}"
        for (rel, name) in INVENTORY_CLASSES
        if name.endswith("TicketContract")
    )
    scanned = sorted(
        f"{rel}:{name}"
        for (rel, name) in scan_classes(SRC_ROOT)
        if name.endswith("TicketContract")
    )
    assert listed == canonical
    assert scanned == canonical


@pytest.mark.unit
def test_only_one_ticket_contract_model_rejects_a_planted_second(
    tmp_path: Path,
) -> None:
    """A planted second ticket contract model is unlisted, so the inventory fails."""
    _write(
        tmp_path,
        "models/contracts/ticket/model_other_ticket_contract.py",
        "class ModelOtherTicketContract:\n    pass\n",
    )

    found = scan_classes(tmp_path)

    assert set(found) - set(INVENTORY_CLASSES) - set(EXCLUDED_CLASSES) == {
        (
            "models/contracts/ticket/model_other_ticket_contract.py",
            "ModelOtherTicketContract",
        )
    }


@pytest.mark.unit
def test_second_definition_fails(tmp_path: Path) -> None:
    """A planted second ModelTicketContract is found by the ratchet."""
    planted = tmp_path / "models" / "contracts" / "ticket"
    planted.mkdir(parents=True)
    (planted / "model_other_ticket_contract.py").write_text(
        "class ModelTicketContract:\n    pass\n", encoding="utf-8"
    )
    canonical = tmp_path / CANONICAL_TICKET_MODEL_PATH
    canonical.parent.mkdir(parents=True)
    canonical.write_text("class ModelTicketContract:\n    pass\n", encoding="utf-8")

    found = scan_classes(tmp_path)

    assert second_definitions(found) == [
        "models/contracts/ticket/model_other_ticket_contract.py:ModelTicketContract"
    ]


def _write(root: Path, rel: str, source: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")


_SHARED_IS_DONE = (
    "class ModelTicketContract:\n"
    "    def is_done(self) -> bool:\n"
    '        """Done."""\n'
    "        return is_ticket_complete(phase_done=True)\n"
)


@pytest.mark.unit
def test_differently_named_ticket_model_fails(tmp_path: Path) -> None:
    """A ticket model whose name is in no list is found and reported as unlisted."""
    _write(
        tmp_path, "models/ticket/model_other.py", "class ModelOtherTicket:\n    pass\n"
    )

    found = scan_classes(tmp_path)

    assert ("models/ticket/model_other.py", "ModelOtherTicket") in found
    assert set(found) - set(INVENTORY_CLASSES) - set(EXCLUDED_CLASSES) == {
        ("models/ticket/model_other.py", "ModelOtherTicket")
    }


@pytest.mark.unit
def test_shared_is_done_passes_the_completion_scan(tmp_path: Path) -> None:
    """The control: a lone is_done that returns the predicate is not a problem."""
    _write(tmp_path, "models/ticket/model_ticket_contract.py", _SHARED_IS_DONE)

    found = scan_is_done(tmp_path)

    assert found == {
        ("models/ticket/model_ticket_contract.py", "ModelTicketContract"): [True]
    }
    assert not [
        p
        for p in completion_problems(found)
        if p.startswith(("unlisted", "2 ", "is_done does not"))
    ]


@pytest.mark.unit
def test_independent_is_done_in_an_inventoried_file_fails(tmp_path: Path) -> None:
    """A second class with its own is_done in a listed file is an unlisted completion."""
    _write(
        tmp_path,
        "models/ticket/model_ticket_contract.py",
        _SHARED_IS_DONE + "\n\nclass ModelTicketView:\n"
        "    def is_done(self) -> bool:\n"
        "        return True\n",
    )

    problems = completion_problems(scan_is_done(tmp_path))

    assert (
        "unlisted is_done: models/ticket/model_ticket_contract.py:ModelTicketView"
        in problems
    )


@pytest.mark.unit
def test_second_is_done_in_the_same_class_fails(tmp_path: Path) -> None:
    """A redefinition inside the listed class is counted, not merged into one file entry."""
    _write(
        tmp_path,
        "models/ticket/model_ticket_contract.py",
        _SHARED_IS_DONE + "    def is_done(self) -> bool:\n        return True\n",
    )

    problems = completion_problems(scan_is_done(tmp_path))

    assert (
        "2 is_done definitions: models/ticket/model_ticket_contract.py:ModelTicketContract"
        in problems
    )


@pytest.mark.unit
def test_is_done_that_discards_the_predicate_fails(tmp_path: Path) -> None:
    """Calling the predicate and returning an independent result is not the policy."""
    _write(
        tmp_path,
        "models/ticket/model_ticket_contract.py",
        "class ModelTicketContract:\n"
        "    def is_done(self) -> bool:\n"
        "        is_ticket_complete(phase_done=True)\n"
        "        return True\n",
    )

    problems = completion_problems(scan_is_done(tmp_path))

    assert (
        "is_done does not return is_ticket_complete: models/ticket/model_ticket_contract.py:ModelTicketContract"
        in problems
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    [
        "src/omnibase_core/nodes/node_other/handler.py",
        "scripts/other.py",
        ".github/workflows/other.yml",
    ],
)
def test_every_path_listed_fails_at_commit_in_each_scanned_root(path: str) -> None:
    """Each scanned root's paths match the ticket-model-inventory hook's files pattern."""
    config = yaml.safe_load(
        (SRC_ROOT.parents[1] / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    )
    hooks = [
        hook
        for repo in config["repos"]
        for hook in repo["hooks"]
        if hook["id"] == "ticket-model-inventory"
    ]
    assert len(hooks) == 1
    assert re.search(hooks[0]["files"], path) is not None
