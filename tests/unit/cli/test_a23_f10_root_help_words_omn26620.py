# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-26620 Amendment 23 fixer f10, item 7: ``onex --help`` in the customer's words.

A customer-path run found "check this machine", "Run diagnostic checks on your ONEX
environment", "Display information about omnibase_core" and other "ONEX" lines in the root
help. Failure modes: a help line says "this machine", "ONEX" or a package name (H1); a
command is dropped or hidden while the words change (H2).
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from omnibase_core.cli.cli_commands import cli

pytestmark = pytest.mark.unit

_NOT_CUSTOMER_WORDS = ("this machine", "ONEX", "omnibase_core")
_OWN_COMMANDS = ("doctor", "health", "info", "init", "new", "validate")


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"], terminal_width=200)
    assert result.exit_code == 0, result.output
    return result.output


def test_root_help_says_this_computer_and_onex() -> None:
    """H1."""
    # The customer's part: the developer commands the operator switch adds are not.
    said = _root_help().split("Developer commands:", 1)[0]
    assert [w for w in _NOT_CUSTOMER_WORDS if w in said] == [], said
    assert "onex doctor" in said and "check this computer" in said


@pytest.mark.parametrize("name", _OWN_COMMANDS)
def test_each_own_command_is_still_listed_in_plain_words(name: str) -> None:
    """H1, H2."""
    said = _root_help()
    line = next(
        (row for row in said.splitlines() if row.strip().startswith(name + " ")), None
    )
    assert line is not None, f"{name} is no longer listed:\n{said}"
    assert [w for w in _NOT_CUSTOMER_WORDS if w in line] == [], line
