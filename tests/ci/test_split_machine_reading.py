# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""A test part prints a machine reading at start and again when it is slow (OMN-19615).

One of the forty test parts ran several times slower than usual and was cancelled
at the job limit, and its log said nothing about the machine. Both pytest steps of
``test-parallel`` now print a reading before pytest starts and, once pytest has run
past the slow mark of a committed setting, again at each interval. The reading
never changes pytest's exit code. The reader is stdlib Python written by a
step of that job. These tests run the workflow's own step scripts, drive the
written reader over a fake ``/proc`` tree and stand in for ``uv``.
"""

from __future__ import annotations

import functools
import importlib.util
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
SETTINGS_PATH = REPO_ROOT / "config" / "machine_reading.yaml"
PYTEST_STEPS = ("Run pytest (smart selection)", "Run pytest (full suite)")
ARGUMENT_MARKER = "argument-that-must-not-be-printed"
READER_STEP = "Write the machine reading reader"
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"


def _stat_line(pid: int, name: str, ppid: int, ticks: int) -> str:
    fields = ["S", str(ppid), *["0"] * 9, str(ticks), "0", *["0"] * 30]
    return f"{pid} ({name}) {' '.join(fields)}\n"


def _write_process(proc: Path, pid: int, name: str, ppid: int, ticks: int) -> None:
    entry = proc / str(pid)
    entry.mkdir(exist_ok=True)
    (entry / "stat").write_text(_stat_line(pid, name, ppid, ticks))
    (entry / "cmdline").write_text(f"{name}\0--key={ARGUMENT_MARKER}\0")
    (entry / "environ").write_text(f"VALUE={ARGUMENT_MARKER}\0")


def _write_cpu(proc: Path, *, user: int, iowait: int, steal: int) -> None:
    line = f"{user} 0 0 0 {iowait} 0 0 {steal} 0 0"
    (proc / "stat").write_text(f"cpu {line}\ncpu0 {line}\ncpu1 {line}\n")


def _fake_proc(root: Path) -> Path:
    proc = root / "proc"
    (proc / "pressure").mkdir(parents=True)
    (proc / "loadavg").write_text("3.50 2.25 1.00 2/400 999\n")
    (proc / "meminfo").write_text(
        "MemTotal: 16000000 kB\nMemFree: 1000000 kB\nMemAvailable: 8192000 kB\n"
        "SwapFree: 2048000 kB\n"
    )
    (proc / "pressure" / "io").write_text(
        "some avg10=12.50 avg60=3.00 avg300=1.00 total=1\n"
    )
    (proc / "cpuinfo").write_text("processor : 0\nmodel name : Example CPU 9000\n")
    _write_cpu(proc, user=100, iowait=10, steal=0)
    _write_process(proc, 10, "step-shell", 1, 0)
    _write_process(proc, 11, "own-child", 10, 0)
    _write_process(proc, 20, "backup (daily)", 1, 0)
    _write_process(proc, 30, "indexer", 1, 0)
    return proc


@functools.cache
def _job() -> dict[str, Any]:
    # Parsed once: the workflow is large and the hosted evidence check has a
    # per-check time budget.
    workflow = yaml.load(
        CI_WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.CSafeLoader
    )
    job: dict[str, Any] = workflow["jobs"]["test-parallel"]
    return job


def _step_script(name: str) -> str:
    (step,) = [s for s in _job()["steps"] if s.get("name") == name]
    script: str = step["run"]
    for expression, value in (
        ("${{ needs.detect-changes.outputs.selected_paths }}", '["tests/x"]'),
        ("${{ needs.detect-changes.outputs.split_count }}", "40"),
        ("${{ matrix.split }}", "7"),
    ):
        script = script.replace(expression, value)
    return script


def _write_reader(runner_temp: Path) -> Path:
    """Run the workflow's own step that writes the reader."""
    bash = shutil.which("bash")
    assert bash is not None
    subprocess.run(
        [bash, "-e", "-c", _step_script(READER_STEP)],
        env={"RUNNER_TEMP": str(runner_temp), "PATH": SYSTEM_PATH},
        timeout=30,
        check=True,
    )
    return runner_temp / "machine_reading.py"


def _load_reader(tmp_path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "machine_reading_under_test", _write_reader(tmp_path)
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reading_text(
    tmp_path: Path,
    proc: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *extra: str,
) -> str:
    reader = _load_reader(tmp_path)

    def advance(_seconds: float) -> None:
        if not proc.exists():
            return
        _write_cpu(proc, user=150, iowait=30, steal=30)
        _write_process(proc, 11, "own-child", 10, 900)
        _write_process(proc, 20, "backup (daily)", 1, 80)
        _write_process(proc, 30, "indexer", 1, 20)

    monkeypatch.setattr(reader.time, "sleep", advance)
    arguments = ["--settings", str(SETTINGS_PATH), "--proc-root", str(proc)]
    assert reader.main([*arguments, "--skip-tree", "10", *extra]) == 0
    return capsys.readouterr().out


def test_reading_names_every_required_measure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    proc = _fake_proc(tmp_path)

    text = _reading_text(
        tmp_path, proc, monkeypatch, capsys, "--runner-name", "runner-a"
    )

    assert "runner name: runner-a" in text
    assert "cpu model: Example CPU 9000" in text
    assert "processor count: 2" in text
    assert "load average: 3.50 2.25 1.00" in text
    assert "free memory: available 8000 MiB" in text
    assert "io pressure some avg10=12.50" in text
    assert "iowait 20.0%" in text
    assert "cpu steal: 30.0%" in text


def test_busiest_processes_are_other_names_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    text = _reading_text(tmp_path, _fake_proc(tmp_path), monkeypatch, capsys)

    assert text.index("backup (daily)") < text.index("indexer")
    assert "own-child" not in text
    assert "step-shell" not in text
    assert ARGUMENT_MARKER not in text


def test_a_value_that_cannot_be_read_is_printed_as_not_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    text = _reading_text(tmp_path, tmp_path / "absent", monkeypatch, capsys)

    for label in (
        "runner name",
        "cpu model",
        "processor count",
        "load average",
        "free memory",
        "disk wait",
        "cpu steal",
        "busiest other processes",
    ):
        assert f"{label}: not read" in text


def test_a_process_name_cannot_start_a_workflow_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    proc = _fake_proc(tmp_path)
    _write_process(proc, 40, "x\n::error::y", 1, 0)

    text = _reading_text(tmp_path, proc, monkeypatch, capsys)

    assert not any(line.startswith("::") for line in text.splitlines())


def test_reading_repeats_only_after_the_slow_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _load_reader(tmp_path)
    now = [0.0]
    printed: list[float] = []
    monkeypatch.setattr(reader.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(reader.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(reader, "alive", lambda _pid: now[0] < 170)
    monkeypatch.setattr(reader, "reading", lambda *_: printed.append(now[0]))

    reader.watch(
        reader.argparse.Namespace(skip_tree=1),
        {"slow_mark_seconds": 100, "interval_seconds": 30},
    )

    assert printed == [100.0, 130.0, 160.0]


def test_a_broken_setting_fails_the_watcher_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reader = _load_reader(tmp_path)
    settings = tmp_path / "settings.yaml"
    settings.write_text("slow_mark_seconds: soon\n")

    assert reader.main(["--settings", str(settings), "--watch"]) == 1
    assert "slow mark: not read" in capsys.readouterr().out


def test_committed_setting_carries_the_slow_mark_and_its_basis() -> None:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    settings = yaml.safe_load(text)

    assert settings["slow_mark_seconds"] == 40 * 60
    assert settings["slow_mark_seconds"] < _job()["timeout-minutes"] * 60
    assert settings["interval_seconds"] > 0
    assert "# " in text
    assert "Basis:" in text


def _run_step(
    tmp_path: Path,
    name: str,
    *,
    pytest_exit: int,
    wait_for_slow_run: bool,
    settings: str,
) -> subprocess.CompletedProcess[str]:
    """Run the step's own script; the stand-in ``uv`` is pytest."""
    _write_reader(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "machine_reading.yaml").write_text(settings)
    stand_in = tmp_path / "bin" / "uv"
    stand_in.parent.mkdir()
    log = tmp_path / "step.log"
    wait = (
        f"for _ in $(seq 200); do grep -q 'reading (slow run)' '{log}' && break; "
        "sleep 0.1; done\n"
        if wait_for_slow_run
        else ""
    )
    stand_in.write_text(
        f"#!/usr/bin/env bash\n{wait}echo pytest-ran; exit {pytest_exit}\n"
    )
    stand_in.chmod(0o755)
    bash = shutil.which("bash")
    assert bash is not None
    env = {
        "PATH": f"{stand_in.parent}:{SYSTEM_PATH}",
        "RUNNER_TEMP": str(tmp_path),
        "RUNNER_NAME": "runner-under-test",
        "PYTEST_XDIST_WORKERS": "1",
    }
    with log.open("a", encoding="utf-8") as stream:
        result = subprocess.run(
            [bash, "-e", "-c", _step_script(name)],
            cwd=tmp_path,
            env=env,
            stdout=stream,
            stderr=subprocess.PIPE,
            text=True,
            timeout=25,
            check=False,
        )
    result.stdout = log.read_text(encoding="utf-8")
    return result


@pytest.mark.parametrize("name", PYTEST_STEPS)
def test_step_reads_at_start_and_again_while_pytest_is_slow(
    tmp_path: Path, name: str
) -> None:
    result = _run_step(
        tmp_path,
        name,
        pytest_exit=3,
        wait_for_slow_run=True,
        settings="slow_mark_seconds: 1\ninterval_seconds: 60\nsample_seconds: 0\n",
    )

    assert result.returncode == 3, result.stderr
    out = result.stdout
    assert out.index("machine reading (start)") < out.index("pytest-ran")
    assert out.index("machine reading (slow run)") < out.index("pytest-ran")
    assert "runner name: runner-under-test" in out


@pytest.mark.parametrize("name", PYTEST_STEPS)
def test_step_scripts_tokenize_for_the_test_root_collection_check(name: str) -> None:
    # The check splits this block with shlex, where an apostrophe in a shell
    # comment opens a quotation that never closes.
    script = re.sub(r"\$\{\{.*?\}\}", "GH_EXPR", _step_script(name), flags=re.S)
    tokens = shlex.split(script.replace("\\\n", " "))
    # The check reads only the full-suite step, taking paths from the first such
    # token, so there it must be the invocation and not a word of a comment.
    if name == "Run pytest (full suite)":
        assert tokens[tokens.index("pytest") - 1] == "run"
    else:
        assert "pytest" in tokens


@pytest.mark.parametrize("name", PYTEST_STEPS)
def test_a_broken_reading_leaves_the_pytest_exit_code(
    tmp_path: Path, name: str
) -> None:
    result = _run_step(
        tmp_path, name, pytest_exit=0, wait_for_slow_run=False, settings="not: valid\n"
    )

    assert result.returncode == 0, result.stderr
    assert "pytest-ran" in result.stdout
