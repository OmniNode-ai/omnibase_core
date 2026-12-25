# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""A ``python -m`` target with no entry point is refused (OMN-28348)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from omnibase_core.nodes.node_module_entry_check_compute.runtime_module_entry_check import (
    main,
)
from tests.unit.conftest import isolated_sys_modules

pytestmark = pytest.mark.unit

# Planted stand-in for a scanned package that this environment does not install.
PACKAGE = "omnimemory"
WORKFLOW = ".github/workflows/ci.yml"
BASELINE = ".onex_ratchets/module_entry_baseline.txt"
RUNTIME = (
    "omnibase_core.nodes.node_module_entry_check_compute.runtime_module_entry_check"
)


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _workflow(root: Path, *commands: str) -> None:
    steps = "".join(
        "      - run: |\n" + "".join(f"          {line}\n" for line in c.split("\n"))
        for c in commands
    )
    _write(root, WORKFLOW, f"jobs:\n  check:\n    steps:\n{steps}")


def _is_planted(name: str) -> bool:
    return name.split(".", maxsplit=1)[0] == PACKAGE


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A checked repository whose modules are importable from ``installed``."""
    installed = tmp_path / "installed"
    _write(installed, f"{PACKAGE}/__init__.py", "")
    # Raising at import time shows the check reads the target and never runs it.
    _write(installed, f"{PACKAGE}/functions_only.py", "def main():\n    return 0\n")
    _write(installed, f"{PACKAGE}/explodes.py", "raise RuntimeError('imported')\n")
    _write(
        installed,
        f"{PACKAGE}/guarded.py",
        "def main():\n    return 0\n\n\nif __name__ == '__main__':\n    main()\n",
    )
    _write(installed, f"{PACKAGE}/runnable/__init__.py", "")
    _write(installed, f"{PACKAGE}/runnable/__main__.py", "print('ran')\n")
    _write(installed, f"{PACKAGE}/bare/__init__.py", "")
    monkeypatch.syspath_prepend(str(installed))
    root = tmp_path / "repo"
    root.mkdir()
    with isolated_sys_modules(_is_planted):
        yield root
        # The planted modules go; the context then puts back the real ones.
        for name in [n for n in sys.modules if _is_planted(n)]:
            sys.modules.pop(name)


def _run(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["--root", str(root)])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_refuses_no_entry_in_workflow_run(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(repo, f"echo start\nuv run python -m {PACKAGE}.functions_only src/")
    code, out = _run(repo, capsys)
    assert code == 1
    assert f"{WORKFLOW}:6: {PACKAGE}.functions_only" in out


@pytest.mark.parametrize("name", [".pre-commit-config.yaml", ".pre-commit-hooks.yaml"])
def test_refuses_no_entry_in_hook_entry(
    repo: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    hook = f"- id: x\n  entry: env -u PYTHONPATH python3 -m {PACKAGE}.functions_only\n"
    if name == ".pre-commit-config.yaml":
        hook = (
            "repos:\n- repo: local\n  hooks:\n  - id: x\n"
            f"    entry: python -m {PACKAGE}.functions_only\n"
        )
    _write(repo, name, hook)
    code, out = _run(repo, capsys)
    assert code == 1
    assert f"{name}:{hook.count(chr(10))}: {PACKAGE}.functions_only" in out


def test_refuses_no_entry_in_hook_args_and_composite_action(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(
        repo,
        ".pre-commit-config.yaml",
        "repos:\n- repo: local\n  hooks:\n  - id: x\n    entry: python -m\n"
        f"    args: [{PACKAGE}.bare]\n",
    )
    _write(
        repo,
        ".github/actions/a/action.yml",
        "runs:\n  using: composite\n  steps:\n"
        f"  - run: python -I -W ignore -m {PACKAGE}.explodes\n    shell: bash\n",
    )
    code, out = _run(repo, capsys)
    assert code == 1
    assert f".pre-commit-config.yaml:6: {PACKAGE}.bare" in out
    assert f".github/actions/a/action.yml:4: {PACKAGE}.explodes" in out


def test_refuses_no_entry_passes_guard_main_package_and_comment(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(
        repo,
        f"python -m {PACKAGE}.guarded\npython -m {PACKAGE}.runnable\n"
        f"# python -m {PACKAGE}.functions_only\n"
        f"echo ok  # python -m {PACKAGE}.functions_only",
    )
    code, out = _run(repo, capsys)
    assert code == 0, out
    assert "judged=2" in out


def test_refuses_no_entry_reads_a_backslash_split(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(repo, f"uv run python -m \\\n  {PACKAGE}.functions_only")
    code, out = _run(repo, capsys)
    assert code == 1
    assert f"{WORKFLOW}:6: {PACKAGE}.functions_only" in out


def test_refuses_no_entry_counts_a_missing_module_without_refusing(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(repo, f"python -m {PACKAGE}.guarded\npython -m {PACKAGE}.gone")
    code, out = _run(repo, capsys)
    assert code == 0, out
    assert "judged=1 not_judged=1 refused=0" in out
    assert f"not judged: {WORKFLOW}:6: {PACKAGE}.gone" in out


@pytest.mark.parametrize(
    "command",
    ["echo nothing", "python -m pytest", f"python -m {PACKAGE}.gone"],
)
def test_refuses_no_entry_scan_that_judged_no_target_fails(
    repo: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    _workflow(repo, command)
    code, out = _run(repo, capsys)
    assert code == 1
    assert "judged no target" in out


def test_refuses_no_entry_in_its_own_python_m_run(repo: Path) -> None:
    _workflow(repo, f"python -m {PACKAGE}.functions_only")
    env = {"PYTHONPATH": str(repo.parent / "installed")}
    done = subprocess.run(
        [sys.executable, "-m", RUNTIME, "--root", str(repo)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{PACKAGE}.functions_only" in done.stdout


def _baseline(root: Path, *modules: str) -> None:
    _write(root, BASELINE, "".join(f"{WORKFLOW}\t{m}\n" for m in modules))


def test_shrink_only_listed_refusal_passes(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(repo, f"python -m {PACKAGE}.functions_only")
    _baseline(repo, f"{PACKAGE}.functions_only")
    code, out = _run(repo, capsys)
    assert code == 0, out
    assert "refused=0 listed=1" in out


def test_shrink_only_new_refusal_fails(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(repo, f"python -m {PACKAGE}.functions_only\npython -m {PACKAGE}.bare")
    _baseline(repo, f"{PACKAGE}.functions_only")
    code, out = _run(repo, capsys)
    assert code == 1
    assert f"{WORKFLOW}:6: {PACKAGE}.bare" in out
    assert "refused=1 listed=1" in out


@pytest.mark.parametrize("stale", [f"{PACKAGE}.guarded", f"{PACKAGE}.absent"])
def test_shrink_only_listed_line_that_refuses_nothing_fails(
    repo: Path, capsys: pytest.CaptureFixture[str], stale: str
) -> None:
    _workflow(repo, f"python -m {PACKAGE}.guarded")
    _baseline(repo, stale)
    code, out = _run(repo, capsys)
    assert code == 1
    assert f"stale baseline line: {WORKFLOW}\t{stale}" in out


def test_shrink_only_missing_list_file_is_an_empty_list(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(repo, f"python -m {PACKAGE}.functions_only")
    code, out = _run(repo, capsys)
    assert code == 1
    assert "listed=0" in out


def test_shrink_only_line_without_a_tab_fails(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _workflow(repo, f"python -m {PACKAGE}.guarded")
    _write(repo, BASELINE, "# reason\n\nnot-a-row\n")
    code, out = _run(repo, capsys)
    assert code == 1
    assert "malformed baseline line 3" in out
