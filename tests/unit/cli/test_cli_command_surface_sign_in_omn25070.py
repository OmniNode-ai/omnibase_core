# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""``onex login``, ``onex logout`` and ``onex settings`` are customer commands (OMN-25070 step 9(e)).

omnibase_infra registers the three under ``onex.cli``. Without a CUSTOMER entry
in the surface table they are INTERNAL by the fail-closed default, so a
customer would never see them in ``onex --help`` and ``onex login`` would not
resolve without the operator switch.

``settings`` is CUSTOMER only for its no-subcommand view, the account view
(OMN-25070 amendment 3): omnimarket's ``settings`` group also carries the
operator commands, which a customer is never shown; an operator still lists them
with the switch on. A subcommand added later is hidden from customers too, until
it is allowed by name: ``seed`` was added by another repository and a list of
hidden names did not know it.
"""

from __future__ import annotations

import click
import pytest
from click.testing import CliRunner

from omnibase_core.cli.cli_commands import _LazyCoreCommandGroup
from omnibase_core.enums.enum_cli_command_surface import EnumCliCommandSurface
from omnibase_core.models.cli.model_cli_command_surface import (
    CUSTOMER_SUBCOMMANDS,
    OPERATOR_SWITCH_ENV,
    command_is_visible,
    customer_command_names,
    declared_surface,
    subcommand_is_visible,
)

pytestmark = pytest.mark.unit

SIGN_IN = ("login", "logout", "settings")


@pytest.mark.parametrize("name", SIGN_IN)
def test_sign_in_commands_are_declared_customer(name: str) -> None:
    assert declared_surface(name) is EnumCliCommandSurface.CUSTOMER
    assert name in customer_command_names()


@pytest.mark.parametrize("name", SIGN_IN)
def test_sign_in_commands_are_visible_without_the_operator_switch(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    assert command_is_visible(name, click.Context(click.Group()).meta)


def test_control_an_internal_group_stays_hidden_without_the_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    assert not command_is_visible("kafka", click.Context(click.Group()).meta)


# "added-later" stands for a subcommand core has never heard of.
OPERATOR_SETTINGS = ("set", "get", "list", "bootstrap-file", "seed", "added-later")


@pytest.mark.parametrize("name", OPERATOR_SETTINGS)
def test_settings_operator_subcommands_are_hidden_from_a_customer(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    assert not subcommand_is_visible("settings", name)


@pytest.mark.parametrize("name", OPERATOR_SETTINGS)
def test_settings_operator_subcommands_are_listed_for_an_operator(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(OPERATOR_SWITCH_ENV, "1")
    assert subcommand_is_visible("settings", name)


def test_control_a_subcommand_of_a_group_with_no_operator_list_stays_visible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    assert "delegation" not in CUSTOMER_SUBCOMMANDS
    assert subcommand_is_visible("delegation", "status")


def _root_with_settings() -> _LazyCoreCommandGroup:
    """A root group holding a settings group shaped like omnimarket's: an account
    view when run alone, and the operator subcommands."""

    @click.group("settings", invoke_without_command=True)
    @click.pass_context
    def settings(ctx: click.Context) -> None:
        if ctx.invoked_subcommand is None:
            click.echo("Account:      person@example.com")

    for name in OPERATOR_SETTINGS:
        settings.add_command(click.Command(name, callback=lambda: click.echo("ran")))
    root = _LazyCoreCommandGroup(name="onex", lazy_commands={})
    root.add_command(settings)
    return root


def test_onex_settings_alone_shows_the_account_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    result = CliRunner().invoke(_root_with_settings(), ["settings"])
    assert result.exit_code == 0, result.output
    assert "Account:      person@example.com" in result.output


def test_a_customer_settings_help_lists_no_operator_subcommand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    result = CliRunner().invoke(_root_with_settings(), ["settings", "--help"])
    assert result.exit_code == 0, result.output
    listed = (
        result.output.split("Commands:")[-1] if "Commands:" in result.output else ""
    )
    assert [name for name in OPERATOR_SETTINGS if name in listed.split()] == []


@pytest.mark.parametrize("name", OPERATOR_SETTINGS)
def test_a_customer_cannot_run_an_operator_settings_subcommand(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    result = CliRunner().invoke(_root_with_settings(), ["settings", name])
    assert result.exit_code == 2
    assert "No such command" in result.output


@pytest.mark.parametrize("name", OPERATOR_SETTINGS)
def test_an_operator_lists_and_runs_the_operator_settings_subcommands(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(OPERATOR_SWITCH_ENV, "1")
    root = _root_with_settings()
    listed = CliRunner().invoke(root, ["settings", "--help"]).output
    assert name in listed.split("Commands:")[-1].split()
    result = CliRunner().invoke(root, ["settings", name])
    assert result.exit_code == 0, result.output
    assert "ran" in result.output


def test_the_customer_view_leaves_the_group_itself_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(OPERATOR_SWITCH_ENV, raising=False)
    root = _root_with_settings()
    CliRunner().invoke(root, ["settings", "--help"])
    group = root.commands["settings"]
    assert isinstance(group, click.Group)
    assert sorted(group.commands) == sorted(OPERATOR_SETTINGS)
