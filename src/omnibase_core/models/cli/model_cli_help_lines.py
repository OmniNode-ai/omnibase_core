# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The one-line help an ``onex`` extension package declares for its command (OMN-26615).

A package declares each command's help in the ``onex.cli.help`` entry-point group:
entry name = command name, value = an object reference, ``module:ATTRIBUTE``, to a
string holding the help text. ``--help`` then imports one small help module instead
of the command. The value is a reference and not the text itself because
``importlib_metadata`` 8.x parses every entry point value as ``module:attr`` when it
builds the entry point, so help text as a value made ``entry_points()`` raise
ValueError in any process that imported it (OMN-24239: ``import cognee`` in the h053
memory pilot venv, failing every daily run since 2026-11-29).
"""

from __future__ import annotations

from collections.abc import Iterable
from importlib.metadata import entry_points

HELP_GROUP = "onex.cli.help"


def declared_help_lines(command_names: Iterable[str]) -> dict[str, str]:
    """The one-line help each named command's package declares, by command name.

    A declared reference that does not load, or does not name a string, yields no
    line for that command: the page then loads the command and prints its own help,
    which is the same text, so a broken declaration costs the import and nothing
    else. The producers' drift tests are what keep a declaration true. A value in
    the shape of a package built before OMN-24239, the help text itself, is one that
    does not load.
    """
    wanted = set(command_names)
    lines: dict[str, str] = {}
    for entry_point in entry_points(group=HELP_GROUP):
        if entry_point.name not in wanted:
            continue
        try:
            line = entry_point.load()
        except (ImportError, AttributeError, ValueError):
            continue
        if isinstance(line, str):
            lines[entry_point.name] = line
    return lines
