# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Whole-tree ratchet: compute and reducer nodes do no outside work (OMN-28360).

This module is the ratchet and its tests. ``detect`` joins the findings of
``ValidatorNoIoOutsideEffects`` with those of ``ValidatorNodePurity`` on COMPUTE
and REDUCER nodes, and the shared baselined hook compares them with the committed
list, which only shrinks. Neither check takes a marker that switches a line off.

After mending a listed line, shrink the list::

    uv run python tests/ci/test_node_purity_ratchet_omn27106.py --dir src \\
        --baseline .onex_ratchets/no_io_outside_effects_baseline.yaml --write-baseline
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml

from omnibase_core.enums.enum_node_kind import EnumNodeKind
from omnibase_core.models.finding_baseline.model_finding_detect_result import (
    ModelFindingDetectResult,
)
from omnibase_core.models.finding_baseline.model_source_finding import (
    ModelSourceFinding,
)
from omnibase_core.models.nodes.no_utcnow_check.model_source_file import (
    ModelSourceFile,
)
from omnibase_core.models.validation.model_canonical_file_shape_facts import (
    ModelCanonicalFileShapeFacts,
)
from omnibase_core.nodes.node_finding_baseline_check_effect.runtime_finding_baseline_check import (
    run_baselined_hook,
)
from omnibase_core.validation.checker_canonical_file_shape import (
    check as check_file_shape,
)
from omnibase_core.validation.checker_canonical_file_shape import (
    load_rule_set,
)
from omnibase_core.validation.validator_canonical_file_shape import (
    ValidatorCanonicalFileShape,
)
from omnibase_core.validation.validator_no_io_outside_effects import (
    ValidatorNoIoOutsideEffects,
)
from omnibase_core.validation.validator_node_purity import (
    ValidatorNodePurity,
    declared_kind_from_contract,
)
from omnibase_core.validators.no_unguarded_git_subprocess import (
    scrub_git_location_env,
)

pytestmark = pytest.mark.unit

_LIST = ".onex_ratchets/list.yaml"
_REAL_LIST = ".onex_ratchets/no_io_outside_effects_baseline.yaml"
_GATE_HOOK = "no-io-outside-effects-ratchet"
_PURE_HANDLER = "def handle():\n    return 42\n"
_IMPURE_HANDLER = (
    "import subprocess\n"
    "from datetime import datetime\n"
    "\n"
    "\n"
    "def handle():\n"
    '    subprocess.run(["echo", "hi"])\n'
    "    return datetime.now()\n"
)
_PURITY_ONLY_HANDLER = (
    'from pathlib import Path\n\n\ndef handle():\n    return Path("a").open()\n'
)


def _nearest_contract(resolved_path: Path) -> Path | None:
    for parent in resolved_path.parents:
        candidate = parent / "contract.yaml"
        if candidate.is_file():
            return candidate
    return None


def _finding_text(path: str, line: int | None, message: str) -> tuple[str, bool]:
    """The detail of a matcher message; any other message cannot be listed."""
    detail, marker, _ = message.removeprefix(f"{path}:{line}: ").partition(
        " in a non-EFFECT node package"
    )
    return (detail, True) if marker else (message, False)


def detect(files: tuple[ModelSourceFile, ...]) -> ModelFindingDetectResult:
    """Findings of both checks, one per line of the second where the first is silent."""
    findings: list[ModelSourceFinding] = []
    validator = ValidatorNoIoOutsideEffects(root=Path.cwd())
    for file in files:
        if not file.path.endswith(".py"):
            continue
        reported_lines: set[int | None] = set()
        for issue in validator.validate_file(Path(file.path)).issues:
            reported_lines.add(issue.line_number)
            text, baselinable = _finding_text(
                file.path, issue.line_number, issue.message
            )
            findings.append(
                ModelSourceFinding(
                    path=file.path,
                    line=issue.line_number or 0,
                    rule=issue.code,
                    text=text,
                    message=text,
                    baselinable=baselinable,
                )
            )
        contract = _nearest_contract(Path(file.path).resolve())
        if contract is None:
            continue
        contract_text = contract.read_text(encoding="utf-8")
        kind = declared_kind_from_contract(contract_text, str(contract))
        if kind not in (EnumNodeKind.COMPUTE, EnumNodeKind.REDUCER):
            continue
        for violation in ValidatorNodePurity().check_source(
            Path(file.path), file.source, declared_kind=kind
        ):
            if violation.line in reported_lines:
                continue
            rule = violation.rule.value
            findings.append(
                ModelSourceFinding(
                    path=file.path,
                    line=violation.line,
                    rule=rule,
                    text=violation.message,
                    message=violation.message,
                    baselinable=True,
                )
            )
    return ModelFindingDetectResult(findings=tuple(findings))


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry, also the ``no-io-outside-effects-ratchet`` commit hook. Return 0 within the baseline, 1 on any other finding."""
    return run_baselined_hook(
        argv,
        hook_id="check-no-io-outside-effects",
        description="Reject I/O outside EFFECT nodes; optional shrink-only baseline.",
        detect=detect,
        default_dirs=("src",),
        remediation=(
            "Move I/O into an EFFECT node, or remove subprocess, datetime.now "
            "and file access from COMPUTE and REDUCER nodes."
        ),
    )


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        env=scrub_git_location_env(),
        check=True,
        text=True,
        capture_output=True,
    )


def _write_file(repo: Path, relative: str, text: str) -> Path:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _commit_all(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.name=Test User",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-m",
        message,
    )


def _set_origin_dev(repo: Path) -> None:
    _git(repo, "update-ref", "refs/remotes/origin/dev", "HEAD")


def _make_repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    node_name: str = "node_one",
    node_type: str = "COMPUTE_GENERIC",
    handler: str = _PURE_HANDLER,
) -> Path:
    repo = tmp_path
    _git(repo, "init")
    _write_file(
        repo,
        f"src/pkg/nodes/{node_name}/contract.yaml",
        f"node_type: {node_type}\n",
    )
    _write_file(repo, f"src/pkg/nodes/{node_name}/handler.py", handler)
    _commit_all(repo, "initial")
    _set_origin_dev(repo)
    monkeypatch.chdir(repo)
    return repo


def _write_baseline(path: str = _LIST) -> int:
    return main(["--dir", "src", "--baseline", path, "--write-baseline"])


def _check() -> int:
    return main(["--dir", "src", "--baseline", _LIST])


def _listed_repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    node_type: str = "COMPUTE_GENERIC",
    handler: str = _PURE_HANDLER,
) -> Path:
    """A repository whose main line holds the node and the list of its breaks."""
    repo = _make_repo(tmp_path, monkeypatch, node_type=node_type, handler=handler)
    assert _write_baseline() == 0
    _commit_all(repo, "list")
    _set_origin_dev(repo)
    return repo


def test_committed_impure_handler_not_listed_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _listed_repo(tmp_path, monkeypatch)
    _write_file(repo, "src/pkg/nodes/node_one/handler.py", _IMPURE_HANDLER)
    _commit_all(repo, "impure handler")
    _set_origin_dev(repo)
    capsys.readouterr()
    assert _check() == 1
    assert "src/pkg/nodes/node_one/handler.py:6:" in capsys.readouterr().out


def test_new_compute_node_with_subprocess_and_clock_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _listed_repo(tmp_path, monkeypatch)
    _write_file(
        repo, "src/pkg/nodes/node_two/contract.yaml", "node_type: COMPUTE_GENERIC\n"
    )
    _write_file(repo, "src/pkg/nodes/node_two/handler.py", _IMPURE_HANDLER)
    capsys.readouterr()
    assert _check() == 1
    out = capsys.readouterr().out
    assert "node_two/handler.py:6:" in out
    assert "node_two/handler.py:7:" in out


def test_list_entry_the_main_line_lacks_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _listed_repo(tmp_path, monkeypatch)
    _write_file(repo, "src/pkg/nodes/node_one/handler.py", _IMPURE_HANDLER)
    assert _write_baseline("grown.yaml") == 0
    (repo / "grown.yaml").replace(repo / _LIST)
    _commit_all(repo, "grown list")
    capsys.readouterr()
    assert _check() == 1
    assert "only shrinks against origin/dev" in capsys.readouterr().out


def test_mended_handler_is_stale_until_its_entry_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _listed_repo(tmp_path, monkeypatch, handler=_IMPURE_HANDLER)
    assert _check() == 0
    _write_file(repo, "src/pkg/nodes/node_one/handler.py", _PURE_HANDLER)
    capsys.readouterr()
    assert _check() == 1
    assert "stale" in capsys.readouterr().out.lower()
    assert _write_baseline() == 0
    assert _check() == 0


def test_line_only_the_purity_check_sees_is_refused_in_compute_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _listed_repo(tmp_path, monkeypatch)
    _write_file(repo, "src/pkg/nodes/node_one/handler.py", _PURITY_ONLY_HANDLER)
    capsys.readouterr()
    assert _check() == 1
    assert "node_one/handler.py:5:" in capsys.readouterr().out


def test_same_line_is_not_refused_in_effect_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _listed_repo(tmp_path, monkeypatch, node_type="EFFECT_GENERIC")
    _write_file(repo, "src/pkg/nodes/node_one/handler.py", _PURITY_ONLY_HANDLER)
    assert _check() == 0


def test_real_tree_is_within_its_list(monkeypatch: pytest.MonkeyPatch) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(repo_root)
    assert (
        main(
            [
                "--dir",
                "src",
                "--baseline",
                _REAL_LIST,
            ]
        )
        == 0
    )


def test_ci_job_runs_this_file_against_the_main_line() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (repo_root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    job = workflow["jobs"]["no-io-outside-effects-validator"]
    # OMN-28303: the draft rule is the one condition this job may carry.
    assert job["if"] == "${{ !github.event.pull_request.draft }}"
    assert "needs" not in job
    assert "continue-on-error" not in job
    steps = job["steps"]
    checkout_steps = [
        step
        for step in steps
        if str(step.get("uses", "")).startswith("actions/checkout")
    ]
    assert checkout_steps
    for step in checkout_steps:
        assert step["with"]["fetch-depth"] == 0
    pytest_steps = [
        step
        for step in steps
        if "uv run pytest tests/ci/test_node_purity_ratchet_omn27106.py -q"
        in str(step.get("run", ""))
    ]
    assert len(pytest_steps) == 1
    step = pytest_steps[0]
    run = step["run"]
    assert "set -euo pipefail" in run
    assert "git rev-parse --verify -q origin/dev" in run
    assert "if" not in step
    assert "continue-on-error" not in step


def _file_shape_codes(config: str) -> list[str]:
    """The file-shape verdict on adding the list, with ``config`` as the hooks."""
    repo_root = Path(__file__).resolve().parents[2]
    manifest = (repo_root / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    facts = ModelCanonicalFileShapeFacts.model_validate(
        {
            "head_tree": {"files": [_REAL_LIST]},
            "has_base": True,
            "declared_texts": [
                {"path": ".pre-commit-config.yaml", "text": config},
                {"path": ".pre-commit-hooks.yaml", "text": manifest},
            ],
            "changes": [{"status": "A", "path": _REAL_LIST, "new_text": "- a\n"}],
        }
    )
    rules = load_rule_set(ValidatorCanonicalFileShape().contract)
    return sorted(issue.code or "" for issue in check_file_shape(facts, rules))


def test_list_file_is_accepted_only_with_its_hook_declared() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    text = (repo_root / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert _file_shape_codes(text) == []
    config = yaml.safe_load(text)
    for repo in config["repos"]:
        repo["hooks"] = [h for h in repo["hooks"] if h["id"] != _GATE_HOOK]
    assert _file_shape_codes(yaml.safe_dump(config)) == ["new-exception-file"]


if __name__ == "__main__":
    sys.exit(main())
