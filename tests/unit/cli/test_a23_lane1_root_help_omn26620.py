# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""``onex --help`` opens with what onex is for (OMN-26620 Amendment 23, item 24, AC136).

Failure modes, listed before the fix:
  R1  the page opens "ONEX CLI - Command line tools for omnibase_core", a package
      name a customer never typed.
  R2  the developer examples (validate, info, health) come before the commands a
      customer runs.
  R3  a command disappears from the page, or from the commands that resolve by name.
  R4  developer commands are mixed into the customer list, with nothing to say
      which is which.
  R5  the page no longer says how to start (onex, or onex setup).
  R6  the page names a ticket id.
"""

from __future__ import annotations

import re

import click
import pytest
from click.testing import CliRunner

from omnibase_core.cli.cli_commands import cli
from omnibase_core.models.cli.model_cli_command_surface import (
    OPERATOR_SWITCH_ENV,
    customer_command_names,
)

pytestmark = pytest.mark.unit

_OPENING = "onex: send coding tasks to the model that fits them."
_START = "Start: onex (opens the onex TUI) or onex setup."


def _page(monkeypatch: pytest.MonkeyPatch, *, operator: bool) -> str:
    if operator:
        monkeypatch.setenv(OPERATOR_SWITCH_ENV, "1")
    else:
        monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


def _listed(section: str) -> list[str]:
    return re.findall(r"^  ([a-z][a-z0-9-]*)\s", section, flags=re.MULTILINE)


def test_the_page_opens_with_what_onex_is_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R1, R5."""
    page = _page(monkeypatch, operator=False)
    lines = [line.strip() for line in page.splitlines() if line.strip()]
    assert lines[1] == _OPENING
    assert lines[2] == _START
    top = page.split("Commands:", 1)[0]
    assert "omnibase_core" not in top
    assert "ONEX CLI -" not in top


def test_the_customer_commands_come_before_the_developer_examples(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R2."""
    page = _page(monkeypatch, operator=False)
    everyday = page.index('onex delegate "explain this regex"')
    developer = page.index("onex validate src/")
    assert everyday < developer
    assert page.index("onex models add <provider>") < developer
    for command in ("onex validate src/", "onex info", "onex --verbose health"):
        assert command in page


def test_the_page_names_no_ticket(monkeypatch: pytest.MonkeyPatch) -> None:
    """R6."""
    page = _page(monkeypatch, operator=True)
    assert re.findall(r"\b[A-Z]{2,5}-\d+\b", page) == []


def test_without_the_operator_switch_only_customer_commands_are_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R4."""
    page = _page(monkeypatch, operator=False)
    assert "Developer commands:" not in page
    listed = _listed(page.split("Commands:", 1)[1])
    assert listed
    assert set(listed) <= customer_command_names()


def test_with_the_switch_developer_commands_are_listed_after_customer_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R3, R4: nothing is removed; the two lists are told apart."""
    page = _page(monkeypatch, operator=True)
    assert page.index("Commands:") < page.index("Developer commands:")
    customer_part, developer_part = page.split("Developer commands:", 1)
    customer_listed = _listed(customer_part.split("Commands:", 1)[1])
    developer_listed = _listed(developer_part)
    assert customer_listed
    assert developer_listed
    assert set(customer_listed) <= customer_command_names()
    assert not set(developer_listed) & customer_command_names()
    ctx = click.Context(cli)
    assert sorted([*customer_listed, *developer_listed]) == sorted(
        cli.list_commands(ctx)
    )


def test_every_command_still_resolves_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """R3."""
    monkeypatch.setenv(OPERATOR_SWITCH_ENV, "1")
    ctx = click.Context(cli)
    names = cli.list_commands(ctx)
    assert {"validate", "info", "health", "doctor", "compliance", "db"} <= set(names)
    for name in names:
        assert cli.get_command(ctx, name) is not None, name
