# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""An onex command group declares its surface; the default view lists only customer groups (OMN-26518).

Failure modes pinned here, one test family per ticket falsifier:
  command_surface_declared
      A group that is registered with no declaration must fail a test; it is never
      defaulted to a surface silently.
  command_surface_default_customer
      ``onex --help``, ``list_commands`` and shell completion list only customer
      groups (click ``hidden=True`` semantics: left out of the listing, still
      callable by name; ``onex scm`` is an internal group every in-house caller
      invokes with the switch unset).
  command_surface_operator_switch
      The operator switch lists and resolves every group.
  command_surface_audit_reads_declaration
      The customer-surface parameter audit reads the same declaration as the
      listing, so a group declared internal is never audited as customer.
  command_surface_seed
      The customer set includes the original proposal, later sign-in and tenant
      groups, and the six groups classified in OMN-26615. The remaining
      11 unclear groups stay internal.
"""

from __future__ import annotations

from importlib.metadata import EntryPoint
from types import ModuleType

import click
import pytest
from click.shell_completion import ShellComplete
from click.testing import CliRunner

from omnibase_core.cli.cli_commands import (
    _CLI_EXTENSION_GROUP,
    _LAZY_BUILTIN_COMMANDS,
    _entry_points,
    _LazyCoreCommandGroup,
    cli,
    register_lazy_cli_extensions,
)

pytestmark = pytest.mark.unit

SWITCH = "ONEX_CLI_SHOW_ALL_COMMANDS"

CUSTOMER_18 = frozenset(
    {
        "validate",
        "info",
        "health",
        "doctor",
        "init",
        "new",
        "delegate",
        "node",
        "skill",
        "metering",
        "cloud",
        "local",
        "dashboard",
        "secret",
        "login",
        "logout",
        "settings",
        "tenant",
    }
)

# The operator's decision of 2026-11-29 (OMN-26615): five unclear groups and the
# undeclared stack group, all registered by omnimarket, are customer groups.
DECIDED_CUSTOMER_6 = frozenset(
    {"setup", "tui", "models", "delegation", "plugins", "stack"}
)

# Amended 2026-12-08 (OMN-25070 amendment 7, AC34): `uninstall` is the customer
# command omnimarket registers; core's package remover is `uninstall-package`.
CUSTOMER_26 = CUSTOMER_18 | DECIDED_CUSTOMER_6 | {"update", "uninstall"}

UNCLEAR_11 = frozenset(
    {
        "contract",
        "demo",
        "registry",
        "install",
        "uninstall-package",
        "run",
        "run-node",
        "config",
        "auth",
        "profile",
        "market",
    }
)


def _surface() -> ModuleType:
    # imported late so each test fails on its own
    from omnibase_core.models.cli import model_cli_command_surface

    return model_cli_command_surface


@pytest.fixture
def switch_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SWITCH, raising=False)


def _listed(group: click.Group) -> list[str]:
    return group.list_commands(click.Context(group))


def _registered_names() -> set[str]:
    names = set(_LAZY_BUILTIN_COMMANDS) | set(cli.commands) | set(cli._lazy_extensions)
    names |= {ep.name for ep in _entry_points(group=_CLI_EXTENSION_GROUP)}
    return names


def _probe_group_with_undeclared_extension() -> _LazyCoreCommandGroup:
    probe = _LazyCoreCommandGroup(name="probe", lazy_commands=_LAZY_BUILTIN_COMMANDS)
    register_lazy_cli_extensions(
        probe,
        [
            EntryPoint(
                name="brand-new-extension",
                # A loadable target: a hidden extension that fails to load is named
                # to the caller (OMN-26044), a healthy one stays hidden.
                value="omnibase_core.cli.cli_registry:registry",
                group=_CLI_EXTENSION_GROUP,
            )
        ],
    )
    return probe


# --------------------------------------------------------------------------
# command_surface_declared
# --------------------------------------------------------------------------


def test_command_surface_declared_every_registered_group_has_a_declaration() -> None:
    """Every group this repo registers, built-in or onex.cli, declares a surface."""
    missing = _surface().undeclared_command_names(sorted(_registered_names()))
    assert missing == [], (
        f"registered with no surface declaration: {missing}. Declare each as "
        "customer or internal; a group is never defaulted silently."
    )


def test_command_surface_declared_positive_control_reports_an_undeclared_group() -> (
    None
):
    """A zero must come from a check that can see a miss."""
    surface = _surface()
    assert surface.undeclared_command_names(["validate", "brand-new-extension"]) == [
        "brand-new-extension"
    ]
    assert surface.declared_surface("brand-new-extension") is None


def test_command_surface_declared_undeclared_extension_is_hidden_not_defaulted_customer(
    switch_off: None,
) -> None:
    """An extension another package registers with no declaration is internal at runtime."""
    probe = _probe_group_with_undeclared_extension()
    assert "brand-new-extension" not in _listed(probe)
    # unlisted, yet callable by name (hidden is not unregistered)
    assert probe.get_command(click.Context(probe), "brand-new-extension") is not None


def test_command_surface_declared_the_declaration_values_are_the_two_surfaces() -> None:
    surface = _surface()
    values = set(surface.CLI_COMMAND_SURFACES.values())
    assert values == {
        surface.EnumCliCommandSurface.CUSTOMER,
        surface.EnumCliCommandSurface.INTERNAL,
    }


# --------------------------------------------------------------------------
# command_surface_default_customer
# --------------------------------------------------------------------------


def test_command_surface_default_customer_list_commands_hides_internal_groups(
    switch_off: None,
) -> None:
    listed = set(_listed(cli))
    assert listed, "the default view must not be empty"
    assert listed <= CUSTOMER_26, (
        f"internal groups in the default view: {listed - CUSTOMER_26}"
    )
    # the core-registered customer groups are all present
    assert {"validate", "info", "health", "doctor", "init", "new"} <= listed


def test_command_surface_default_customer_help_lists_only_customer_groups(
    switch_off: None,
) -> None:
    output = CliRunner().invoke(cli, ["--help"]).output
    for hidden in (
        "compliance",
        "composition-report",
        "bootstrap",
        "hooks",
        "run-node",
    ):
        assert f"\n  {hidden} " not in output, f"{hidden} leaked into onex --help"
    assert "\n  validate " in output


def test_command_surface_default_customer_shell_completion_lists_only_customer_groups(
    switch_off: None,
) -> None:
    completer = ShellComplete(cli, {}, "onex", "_ONEX_COMPLETE")
    names = {item.value for item in completer.get_completions([], "")}
    assert names, "completion must offer the customer groups"
    assert names <= CUSTOMER_26, (
        f"internal groups offered by completion: {names - CUSTOMER_26}"
    )


def test_command_surface_default_customer_get_command_resolves_internal_group_by_name(
    switch_off: None,
) -> None:
    """Hidden is not unregistered: an internal group resolves by name with the switch unset."""
    ctx = click.Context(cli)
    assert cli.get_command(ctx, "compliance") is not None
    probe = _probe_group_with_undeclared_extension()
    assert probe.get_command(click.Context(probe), "brand-new-extension") is not None
    assert "brand-new-extension" not in _listed(probe)
    assert cli.get_command(ctx, "validate") is not None
    assert cli.get_command(ctx, "no-such-group-anywhere") is None


def test_command_surface_default_customer_internal_group_runs_by_name_without_switch(
    switch_off: None,
) -> None:
    result = CliRunner().invoke(cli, ["compliance", "--help"])
    assert result.exit_code == 0, result.output
    assert "No such command" not in result.output


def test_command_surface_default_customer_unknown_name_is_still_no_such_command(
    switch_off: None,
) -> None:
    result = CliRunner().invoke(cli, ["no-such-group-anywhere"])
    assert result.exit_code == 2
    assert "No such command" in result.output


def test_command_surface_default_customer_bare_onex_still_finds_the_tui(
    switch_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bare `onex` in a terminal opens tui (OMN-23413 AC16); tui is a customer group since OMN-26615."""
    from omnibase_core.cli import cli_commands

    opened: list[bool] = []

    @click.command("tui")
    def fake_tui() -> None:
        opened.append(True)

    monkeypatch.setitem(cli.commands, "tui", fake_tui)
    monkeypatch.setattr(cli_commands, "_interactive_terminal", lambda: True)
    assert "tui" in _listed(cli)
    assert cli.get_command(click.Context(cli), "tui") is fake_tui
    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert opened == [True]


# --------------------------------------------------------------------------
# command_surface_operator_switch
# --------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_command_surface_operator_switch_lists_every_group(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(SWITCH, value)
    listed = set(_listed(cli))
    assert set(_LAZY_BUILTIN_COMMANDS) <= listed
    assert {"validate", "info", "health", "discover"} <= listed
    assert "compliance" in listed


def test_command_surface_operator_switch_resolves_and_runs_internal_group_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    assert cli.get_command(click.Context(cli), "compliance") is not None
    result = CliRunner().invoke(cli, ["compliance", "--help"])
    assert result.exit_code == 0, result.output


def test_command_surface_operator_switch_lists_an_undeclared_extension_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    assert "brand-new-extension" in _listed(_probe_group_with_undeclared_extension())


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "garbage"])
def test_command_surface_operator_switch_off_values_keep_the_default_view(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(SWITCH, value)
    assert set(_listed(cli)) <= CUSTOMER_26


# --------------------------------------------------------------------------
# command_surface_audit_reads_declaration
# --------------------------------------------------------------------------


def test_command_surface_audit_reads_declaration_customer_names_match_the_listing(
    switch_off: None,
) -> None:
    """The audit's reader and the default view come from one declaration."""
    surface = _surface()
    assert set(_listed(cli)) == surface.customer_command_names() & _registered_names()


def test_command_surface_audit_reads_declaration_internal_group_is_not_audited_as_customer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    surface = _surface()
    audited = surface.customer_command_names()
    assert "compliance" not in audited
    assert "validate" in audited
    # the reader does not depend on the operator switch: the switch changes the
    # view, never the audit set
    monkeypatch.setenv(SWITCH, "1")
    assert surface.customer_command_names() == audited


def test_command_surface_audit_reads_declaration_a_reclassified_group_leaves_the_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Flip one group in the declaration and both the audit and the view follow."""
    surface = _surface()
    flipped = dict(surface.CLI_COMMAND_SURFACES)
    flipped["validate"] = surface.EnumCliCommandSurface.INTERNAL
    monkeypatch.setattr(surface, "CLI_COMMAND_SURFACES", flipped)
    monkeypatch.delenv(SWITCH, raising=False)
    assert "validate" not in surface.customer_command_names()
    assert "validate" not in _listed(cli)


# --------------------------------------------------------------------------
# command_surface_seed
# --------------------------------------------------------------------------


def test_command_surface_seed_customer_set_includes_all_classified_groups() -> None:
    assert _surface().customer_command_names() == CUSTOMER_26
    assert len(CUSTOMER_18) == 18
    assert len(CUSTOMER_26) == 26


@pytest.mark.parametrize("name", sorted(DECIDED_CUSTOMER_6))
def test_command_surface_seed_decided_six_are_customer_and_visible_without_switch(
    name: str, switch_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    surface = _surface()
    command = click.Group(name=name)
    probe = _LazyCoreCommandGroup(name="probe", lazy_commands={})
    monkeypatch.setattr(
        "omnibase_core.cli.cli_commands._load_extension_command",
        lambda _entry_point: command,
    )
    register_lazy_cli_extensions(
        probe, [EntryPoint(name, "x.y:customer_group", _CLI_EXTENSION_GROUP)]
    )
    assert surface.declared_surface(name) is surface.EnumCliCommandSurface.CUSTOMER
    assert name in _listed(probe)
    assert probe.get_command(click.Context(probe), name) is command


def test_command_surface_seed_unclear_11_are_internal_until_the_operator_decides() -> (
    None
):
    surface = _surface()
    assert surface.UNCLEAR_PENDING_OPERATOR_DECISION == UNCLEAR_11
    assert len(UNCLEAR_11) == 11
    assert surface.internal_command_names() >= UNCLEAR_11
    assert not UNCLEAR_11 & surface.customer_command_names()


def test_command_surface_seed_declares_all_classified_groups() -> None:
    surface = _surface()
    assert (
        len(surface.CLI_COMMAND_SURFACES) == 71
    )  # 63 seeded, stack, sign-in groups, tenant, delegation-hook, and uninstall
    assert len(surface.internal_command_names()) == 45  # 34 internal + 11 unclear


# --------------------------------------------------------------------------
# command_surface_tenant (OMN-26782)
# --------------------------------------------------------------------------


@click.group("tenant")
def _tenant_probe_group() -> None:
    """Create a tenant and mint its gateway keys."""


def test_command_surface_tenant_declared_tenant_group_is_mounted_and_answers_help(
    switch_off: None,
) -> None:
    """A declared `tenant` onex.cli group resolves and `onex tenant --help` answers.

    omnimarket advertises `tenant` in onex.cli; before it was declared CUSTOMER the
    default view answered "No such command 'tenant'".
    """
    probe = _LazyCoreCommandGroup(name="probe", lazy_commands=_LAZY_BUILTIN_COMMANDS)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "omnibase_core.cli.cli_commands._load_extension_command",
            lambda _ep: _tenant_probe_group,
        )
        register_lazy_cli_extensions(
            probe,
            [EntryPoint("tenant", "x.y:tenant_group", _CLI_EXTENSION_GROUP)],
        )
        assert "tenant" in _listed(probe)
        result = CliRunner().invoke(probe, ["tenant", "--help"])
    assert result.exit_code == 0, result.output
    assert "gateway keys" in result.output


def test_command_surface_customer_can_invoke_update(
    switch_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    @click.command("update")
    def update() -> None:
        click.echo("Updating onex")

    probe = _LazyCoreCommandGroup(name="probe", lazy_commands={})
    register_lazy_cli_extensions(
        probe, [EntryPoint("update", "omnimarket.update:command", _CLI_EXTENSION_GROUP)]
    )
    monkeypatch.setattr(
        "omnibase_core.cli.cli_commands._load_extension_command",
        lambda _entry_point: update,
    )
    result = CliRunner().invoke(probe, ["update"])
    assert result.exit_code == 0, result.output
    assert "Updating onex" in result.output
    assert "update" in _listed(probe)


# --------------------------------------------------------------------------
# command_surface_delegation_hook (OMN-26620)
# --------------------------------------------------------------------------


def test_command_surface_delegation_hook_is_declared_internal() -> None:
    """omnimarket registers ``delegation-hook``, the command the onex Claude Code
    plugin's hook runs. It is not a customer command, and it is declared rather
    than left to the undeclared default (OMN-26620 amendment 21)."""
    surface = _surface()
    assert (
        surface.declared_surface("delegation-hook")
        is surface.EnumCliCommandSurface.INTERNAL
    )
    assert "delegation-hook" not in surface.customer_command_names()


def test_command_surface_delegation_hook_is_unlisted_but_runs_by_name_without_switch(
    switch_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plugin's hook calls ``onex delegation-hook`` by name: it must resolve
    with the switch unset, and ``onex --help`` must not list it."""
    command = click.Command(name="delegation-hook")
    probe = _LazyCoreCommandGroup(name="probe", lazy_commands={})
    monkeypatch.setattr(
        "omnibase_core.cli.cli_commands._load_extension_command",
        lambda _entry_point: command,
    )
    register_lazy_cli_extensions(
        probe,
        [EntryPoint("delegation-hook", "x.y:delegation_hook", _CLI_EXTENSION_GROUP)],
    )
    assert "delegation-hook" not in _listed(probe)
    assert probe.get_command(click.Context(probe), "delegation-hook") is command
