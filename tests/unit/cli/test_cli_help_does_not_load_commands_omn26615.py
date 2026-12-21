# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""``onex --help`` does not import an extension to print its help line (OMN-26615).

An extension package declares its command's one-line help in a second entry-point
group, ``onex.cli.help`` (entry name = command name, value = ``module:ATTRIBUTE``
naming a string that holds the help text), so the page imports one small help
module and never the command. The value is a reference, not the text, because
``importlib_metadata`` 8.x parses every entry point value when it builds the entry
point: help text as a value made ``entry_points()`` raise ValueError in any process
that imported it (OMN-24239, ``import cognee`` on h053).

Failure modes pinned here (enumerated before the fix was written):
  help_imports_every_extension
      Rendering the command list called ``get_command`` for every extension, which
      imports the module behind it (omnibase_infra, omnimarket: seconds) just to
      read one help line.
  help_text_changes
      Serving a line from metadata must print exactly what the loading path
      prints, at every terminal width.
  command_no_longer_runs
      The stand-in used for the page must not replace the real command: running it
      still imports the real module and runs it.
  no_metadata_breaks
      An extension that declares no help entry still loads and prints as before.
  entry_for_an_unknown_command
      A help entry that names no registered extension is ignored.
  help_value_is_not_a_reference
      A help entry whose value does not parse as ``module:attr`` (the former help
      text shape) or does not load yields no declared line: the page loads the
      command and prints its own help, the same text.
  help_value_breaks_entry_points
      Every value this fixture declares must parse the way ``importlib_metadata``
      8.x parses it, and ``entry_points()`` must not raise.
  slow_without_a_terminal
      Without a terminal the entry point prints the page in under 1 s (median of
      five) while an extension import costs 1.5 s.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import os
import re
import statistics
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from click.testing import CliRunner

from omnibase_core.cli.cli_commands import (
    _CLI_EXTENSION_GROUP,
    _LazyCoreCommandGroup,
    register_lazy_cli_extensions,
)

pytestmark = pytest.mark.unit

SWITCH = "ONEX_CLI_SHOW_ALL_COMMANDS"
MODULE = "omn26615_ext"
HELP_MODULE = "omn26615_ext_help"
HELP_GROUP = "onex.cli.help"
WITH_HELP = "omn26615-ext"
WITHOUT_HELP = "omn26615-plain"
LONG_HELP = (
    "Serve this install's projection exposures to the local runtime and print what "
    "it found. A second sentence that only the wide terminals can show."
)
PLAIN_HELP = "A command whose package declares no help entry."
HIDDEN = "omn26615-hidden"
DEPRECATED = "omn26615-old"

SLEEP_FILE = "omn26615_sleep.txt"

_SOURCE = f"""\
import time
from pathlib import Path

import click

_sleep = Path(__file__).with_name("{SLEEP_FILE}")
time.sleep(float(_sleep.read_text()) if _sleep.exists() else 0.0)


@click.command(name="{WITH_HELP}", help={LONG_HELP!r})
def cmd() -> None:
    click.echo("ran-with-help")
"""

_PLAIN_SOURCE = f"""\
import click


@click.command(name="{WITHOUT_HELP}", help={PLAIN_HELP!r})
def plain_cmd() -> None:
    click.echo("ran-plain")


@click.command(name="{HIDDEN}", help="A hidden command.", hidden=True)
def hidden_cmd() -> None:
    click.echo("ran-hidden")


@click.command(name="{DEPRECATED}", help="An old command.", deprecated=True)
def old_cmd() -> None:
    click.echo("ran-old")
"""


_HELP_SOURCE = f"""\
WITH_HELP_LINE = {LONG_HELP!r}
NOT_A_LINE = 7
"""


def _make_dist(
    root: Path,
    *,
    declare_help: bool,
    extra_help: str = "",
    help_value: str = f"{HELP_MODULE}:WITH_HELP_LINE",
) -> None:
    (root / f"{MODULE}.py").write_text(_SOURCE, encoding="utf-8")
    (root / f"{HELP_MODULE}.py").write_text(_HELP_SOURCE, encoding="utf-8")
    (root / f"{MODULE}_plain.py").write_text(_PLAIN_SOURCE, encoding="utf-8")
    info = root / f"{MODULE}-1.0.dist-info"
    info.mkdir(exist_ok=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {MODULE}\nVersion: 1.0\n", encoding="utf-8"
    )
    lines = [
        f"[{_CLI_EXTENSION_GROUP}]",
        f"{WITH_HELP} = {MODULE}:cmd",
        f"{WITHOUT_HELP} = {MODULE}_plain:plain_cmd",
        f"{HIDDEN} = {MODULE}_plain:hidden_cmd",
        f"{DEPRECATED} = {MODULE}_plain:old_cmd",
    ]
    if declare_help:
        lines += [f"[{HELP_GROUP}]", f"{WITH_HELP} = {help_value}"]
        if extra_help:
            lines.append(extra_help)
    (info / "entry_points.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def ext(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "site"
    root.mkdir()
    _make_dist(root, declare_help=True)
    monkeypatch.syspath_prepend(str(root))
    monkeypatch.setenv(SWITCH, "1")
    importlib.invalidate_caches()
    sys.modules.pop(MODULE, None)
    sys.modules.pop(HELP_MODULE, None)
    yield root
    sys.modules.pop(MODULE, None)
    sys.modules.pop(HELP_MODULE, None)


def _group() -> _LazyCoreCommandGroup:
    group = _LazyCoreCommandGroup(name="onex", help="root")
    eps = [
        e
        for e in importlib.metadata.entry_points(group=_CLI_EXTENSION_GROUP)
        if e.name.startswith("omn26615")
    ]
    assert eps, "the fixture distribution was not found"
    register_lazy_cli_extensions(group, eps)
    return group


def _render(width: int = 80) -> str:
    result = CliRunner().invoke(_group(), ["--help"], terminal_width=width)
    assert result.exit_code == 0, result.output
    return result.output


def test_help_page_does_not_import_a_declared_extension(ext: Path) -> None:
    page = _render()
    assert WITH_HELP in page
    assert MODULE not in sys.modules, (
        "--help imported the extension module only to read its help line"
    )


@pytest.mark.parametrize("width", [40, 60, 80, 120])
def test_page_text_is_identical_to_the_loading_path(ext: Path, width: int) -> None:
    served = _render(width)
    assert MODULE not in sys.modules
    _make_dist(ext, declare_help=False)
    importlib.invalidate_caches()
    loaded = _render(width)
    assert MODULE in sys.modules, "without metadata the page must load the module"
    assert served == loaded


def test_a_command_with_no_help_entry_still_loads_and_prints(ext: Path) -> None:
    page = _render()
    assert WITHOUT_HELP in page
    assert PLAIN_HELP.split(".")[0] in page


def test_hidden_and_deprecated_commands_keep_their_flags_beside_a_declared_one(
    ext: Path,
) -> None:
    """A package declares no entry for a hidden or deprecated command (its own
    drift test enforces that), so the page still hides one and labels the other,
    while the declared neighbour is served from metadata."""
    page = _render()
    assert HIDDEN not in page
    assert DEPRECATED in page
    assert "DEPRECATED" in page
    assert MODULE not in sys.modules


def test_the_real_command_still_runs_after_the_page(ext: Path) -> None:
    group = _group()
    CliRunner().invoke(group, ["--help"], terminal_width=80)
    assert MODULE not in sys.modules
    result = CliRunner().invoke(group, [WITH_HELP])
    assert result.exit_code == 0, result.output
    assert "ran-with-help" in result.output
    assert MODULE in sys.modules


def test_a_help_entry_for_an_unregistered_command_is_ignored(ext: Path) -> None:
    _make_dist(
        ext,
        declare_help=True,
        extra_help=f"omn26615-ghost = {HELP_MODULE}:WITH_HELP_LINE",
    )
    importlib.invalidate_caches()
    page = _render()
    assert "omn26615-ghost" not in page


def test_the_help_page_imports_the_help_module_and_not_the_command(
    ext: Path,
) -> None:
    page = _render()
    assert "Serve this install's projection" in page
    assert HELP_MODULE in sys.modules
    assert MODULE not in sys.modules


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(LONG_HELP, id="the-former-help-text-shape"),
        pytest.param(f"{HELP_MODULE}:MISSING", id="attribute-does-not-exist"),
        pytest.param("omn26615_no_such_module:LINE", id="module-does-not-exist"),
        pytest.param(f"{HELP_MODULE}:NOT_A_LINE", id="attribute-is-not-a-string"),
    ],
)
def test_a_help_value_that_gives_no_line_falls_back_to_the_command_help(
    ext: Path, value: str
) -> None:
    served = _render()
    sys.modules.pop(HELP_MODULE, None)
    _make_dist(ext, declare_help=True, help_value=value)
    importlib.invalidate_caches()
    page = _render()
    assert MODULE in sys.modules, "a broken declaration must fall back to loading"
    assert page == served


_REFERENCE = re.compile(r"[\w.]+\s*(:\s*[\w.]+\s*)?(\[.*\]\s*)?$")


def test_every_declared_help_value_parses_as_an_object_reference(ext: Path) -> None:
    """importlib_metadata 8.x raises ValueError for any value that is not one."""
    declared = [
        e
        for e in importlib.metadata.entry_points(group=HELP_GROUP)
        if e.name == WITH_HELP
    ]
    assert declared, "the fixture declares a help entry"
    for entry_point in declared:
        assert _REFERENCE.match(entry_point.value), entry_point.value
    assert not _REFERENCE.match(LONG_HELP), "the former help-text value must not pass"
    # The product reader resolves the declared reference to the string it names.
    from omnibase_core.models.cli.model_cli_help_lines import declared_help_lines

    assert declared_help_lines([WITH_HELP]) == {WITH_HELP: LONG_HELP}


def _timed_help(site: Path, monkeypatch: pytest.MonkeyPatch) -> float:
    (site / SLEEP_FILE).write_text("1.5", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(site), *sys.path]))
    started = time.perf_counter()
    done = subprocess.run(
        [sys.executable, "-m", "omnibase_core.cli.cli_commands", "--help"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    elapsed = time.perf_counter() - started
    assert done.returncode == 0, done.stderr.decode()
    assert WITH_HELP.encode() in done.stdout
    return elapsed


def test_without_a_terminal_help_is_under_one_second(
    ext: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The extension's 1.5 s import is not paid on the help page.

    Two bounds, checked in this order: the help-entry median must be
    more than 0.75 s faster than the no-entry median (proving the
    extension is not loaded), and the help-entry median must be under
    1.0 s.  The gap assert runs first, so a failure at the 1.0 s
    assert means the gap assert has already passed.
    """
    with_entry = statistics.median(_timed_help(ext, monkeypatch) for _ in range(5))
    _make_dist(ext, declare_help=False)
    without_entry = statistics.median(_timed_help(ext, monkeypatch) for _ in range(3))
    assert with_entry < without_entry - 0.75, (
        f"with a help entry {with_entry:.2f}s, without {without_entry:.2f}s"
    )
    assert with_entry < 1.0, (
        f"median with help entry {with_entry:.2f}s, expected under 1.0s"
    )


def test_the_harness_measures_the_import_cost(
    ext: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control: with no help entry the 1.5 s import shows in the timing."""
    _make_dist(ext, declare_help=False)
    assert _timed_help(ext, monkeypatch) >= 1.5


_PROBE = f"""\
import importlib.metadata as md
import sys

from click.testing import CliRunner

from omnibase_core.cli.cli_commands import (
    _CLI_EXTENSION_GROUP,
    _LazyCoreCommandGroup,
    register_lazy_cli_extensions,
)

group = _LazyCoreCommandGroup(name="onex", help="root")
eps = [
    e
    for e in md.entry_points(group=_CLI_EXTENSION_GROUP)
    if e.name.startswith("omn26615")
]
register_lazy_cli_extensions(group, eps)
result = CliRunner().invoke(group, ["--help"], terminal_width=80)
assert result.exit_code == 0, result.output
assert "{WITH_HELP}" in result.output
print("IMPORTED" if "{MODULE}" in sys.modules else "NOT_IMPORTED")
"""


def _extension_imported_by_help(site: Path, monkeypatch: pytest.MonkeyPatch) -> bool:
    """Render the help page in a fresh interpreter; was the extension imported?"""
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(site), *sys.path]))
    done = subprocess.run(
        [sys.executable, "-c", _PROBE],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode()
    verdict = done.stdout.decode().strip().splitlines()[-1]
    assert verdict in {"IMPORTED", "NOT_IMPORTED"}, done.stdout.decode()
    return verdict == "IMPORTED"


def test_a_fresh_interpreter_help_page_leaves_the_declared_extension_unimported(
    ext: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC3 mechanism: with a help entry the extension is not in ``sys.modules``
    after the help page is rendered; with the entry removed the same probe finds
    it imported, so the probe can fail.
    """
    assert _extension_imported_by_help(ext, monkeypatch) is False
    _make_dist(ext, declare_help=False)
    assert _extension_imported_by_help(ext, monkeypatch) is True
