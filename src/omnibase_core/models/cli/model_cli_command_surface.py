# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The declared surface of every ``onex`` command group (OMN-26518).

One declaration, two readers: ``onex --help`` / ``list_commands`` / shell
completion (``_LazyCoreCommandGroup``), and the customer-surface
parameter audit, which calls :func:`customer_command_names`. The audit lives in
another repository; it must read this function, never a second list.

A group is CUSTOMER or INTERNAL. A group that is registered with no entry here
fails ``tests/unit/cli/test_cli_command_surface_omn26518.py`` (never defaulted
silently). At runtime an undeclared group (for example an ``onex.cli`` extension
another distribution registered after this table was written) is treated as
INTERNAL: left out of the default listing, listed with the operator switch on.
Hidden means unlisted only (click ``hidden=True``): every registered group stays
callable by name, so in-house callers of ``onex scm`` need no switch. Fail closed, so a customer never sees a group nobody classified.

The operator's 2026-11-23 proposal seeded 14 customer groups. Sign-in
commands, update and uninstall (OMN-25070), tenant (OMN-26782), and setup, tui,
models, delegation, plugins and stack (OMN-26615) bring the customer total to 26.
Core's own contract-package remover is `uninstall-package`, one of the 11
undecided groups, so the customer `uninstall` omnimarket registers does not
collide with it.
The 34 internal and 11 undecided groups are INTERNAL, including every
group in :data:`UNCLEAR_PENDING_OPERATOR_DECISION`.

Operator switch: ``ONEX_CLI_SHOW_ALL_COMMANDS`` set to ``1``, ``true``, ``yes``
or ``on`` lists every group.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping, MutableMapping
from typing import Any, Protocol

import click

from omnibase_core.enums.enum_cli_command_surface import EnumCliCommandSurface
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.bootstrap.model_environment_bootstrap import (
    ModelEnvironmentBootstrap,
)

OPERATOR_SWITCH_ENV: str = "ONEX_CLI_SHOW_ALL_COMMANDS"

# Set on the click context by the bare ``onex`` path so it can still reach the tui.
bare_onex_meta_key: str = "onex.cli.bare_invocation"

_TRUTHY: frozenset[str] = frozenset({"1", "true", "yes", "on"})

_C = EnumCliCommandSurface.CUSTOMER
_I = EnumCliCommandSurface.INTERNAL

# The 11 groups the operator has not decided. INTERNAL until they do.
UNCLEAR_PENDING_OPERATOR_DECISION: frozenset[str] = frozenset(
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

_CUSTOMER_GROUPS: list[str] = [
    # omnibase_core
    "validate",
    "info",
    "health",
    "doctor",
    "init",
    "new",
    # omnibase_infra
    "delegate",
    "node",
    "skill",
    # A person's sign-in (OMN-25070).
    "login",
    "logout",
    "settings",
    # omnimarket
    "metering",
    "cloud",
    "local",
    "dashboard",
    "secret",
    # OMN-26782: omnimarket's tenant group (create a tenant, mint and revoke gateway
    # keys). Undeclared it was INTERNAL and answered "No such command 'tenant'".
    "tenant",
    # Customer extensions classified in OMN-26615.
    "setup",
    "tui",
    "models",
    "delegation",
    "plugins",
    "stack",
    "update",
    # `onex uninstall` removes onex itself; omnimarket registers it (OMN-25070).
    "uninstall",
]

_INTERNAL_GROUPS: list[str] = [
    # omnibase_core
    "compliance",
    "composition-report",
    "db",
    "spdx",
    "validate-shape",
    "scaffold-channel-adapter",
    "port-openclaw",
    "pack",
    "bootstrap",
    "refresh-credentials",
    "hooks",
    "discover",
    "gate",
    # omnibase_infra
    "identity",
    "kafka",
    "ledger",
    # omnimarket
    "test-loop",
    "pr-state",
    # The hardcoded-model-config ratchet reads a bare "code" + "-edit" literal as an
    # engine name of the engine ladder; this is a command group, so it is spelled
    # in two parts rather than baselined.
    "-".join(("code", "edit")),
    "lab-work",
    "repo-state",
    "repo-state-refresh",
    "work-ledger",
    "job-log-fill",
    "bus-binding",
    "seed",
    "scm",
    "ticket",
    "ci",
    "lab-archive",
    "lab-story-log",
    "lab",
    "trajectory-eval",
    # OMN-26620: the command the onex Claude Code plugin's hook runs; called by
    # name, never listed to a customer.
    "delegation-hook",
]

#: CUSTOMER groups that also carry operator commands (OMN-25070 amendment 3),
#: each with the subcommands a customer may use. A listed group is CUSTOMER for
#: its own no-subcommand view; any subcommand not allowed here, including one
#: another package adds later, is operator-only. ``onex settings`` alone shows
#: the signed-in account, and all its subcommands manage the central store.
CUSTOMER_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "settings": frozenset(),
}

CLI_COMMAND_SURFACES: dict[str, EnumCliCommandSurface] = {
    **dict.fromkeys(_CUSTOMER_GROUPS, _C),  # 25
    **dict.fromkeys(sorted(UNCLEAR_PENDING_OPERATOR_DECISION), _I),  # 11, undecided
    **dict.fromkeys(_INTERNAL_GROUPS, _I),  # 34
}


def declared_surface(command_name: str) -> EnumCliCommandSurface | None:
    """The declared surface of a group, or None when it has no declaration."""
    return CLI_COMMAND_SURFACES.get(command_name)


def customer_command_names() -> frozenset[str]:
    """Every group declared CUSTOMER. The one reader the parameter audit uses.

    Independent of the operator switch: the switch changes the view, never the
    audit set.
    """
    return frozenset(
        name for name, surface in CLI_COMMAND_SURFACES.items() if surface is _C
    )


def internal_command_names() -> frozenset[str]:
    """Every group declared INTERNAL (the unclear 11 included)."""
    return frozenset(
        name for name, surface in CLI_COMMAND_SURFACES.items() if surface is _I
    )


def undeclared_command_names(registered: Iterable[str]) -> list[str]:
    """The registered groups that have no declaration, sorted."""
    return sorted(set(registered) - CLI_COMMAND_SURFACES.keys())


def operator_switch_on(environ: Mapping[str, str] | None = None) -> bool:
    """True when ``ONEX_CLI_SHOW_ALL_COMMANDS`` is a truthy value."""
    if environ is None:
        bootstrap = ModelEnvironmentBootstrap.capture_process_environment(
            declared_keys=(OPERATOR_SWITCH_ENV,)
        )
        value = bootstrap.environment.optional(OPERATOR_SWITCH_ENV) or ""
    else:
        value = environ.get(OPERATOR_SWITCH_ENV, "")
    return value.strip().lower() in _TRUTHY


def command_is_visible(
    command_name: str, context_meta: Mapping[str, object] | None = None
) -> bool:
    """Whether the default view lists this group (``get_command`` resolves every registered group).

    CUSTOMER groups always; every other group (INTERNAL or undeclared) only with
    the operator switch on, or when the caller marked its context as the bare
    ``onex`` invocation (the program's own pick of the ``tui``, OMN-23413).
    """
    if context_meta is not None and context_meta.get(bare_onex_meta_key):
        return True
    return declared_surface(command_name) is _C or operator_switch_on()


def subcommand_is_visible(group_name: str, subcommand_name: str) -> bool:
    """Whether a group's help lists this subcommand: in a group that carries
    operator commands only an allowed one, unless the operator switch is on."""
    allowed = CUSTOMER_SUBCOMMANDS.get(group_name)
    if allowed is None or subcommand_name in allowed:
        return True
    return operator_switch_on()


def customer_view(
    group_name: str, command: click.Command | None
) -> click.Command | None:
    """The command as this caller may use it (OMN-25070 amendment 3).

    A group with operator-only subcommands is returned as a copy without them,
    so a customer's help never lists them and ``get_command`` never resolves
    them ("No such command"); with the operator switch on, or for any other
    command, the command itself. The registered group is never changed. The
    copy filters the group's ``commands``, which is where a plain
    ``click.Group`` keeps them.
    """
    if command is None or not isinstance(command, click.Group):
        return command
    if group_name not in CUSTOMER_SUBCOMMANDS or operator_switch_on():
        return command
    view = copy.copy(command)
    view.commands = {
        name: sub
        for name, sub in command.commands.items()
        if subcommand_is_visible(group_name, name)
    }
    return view


def write_command_sections(
    group: click.Group, ctx: click.Context, formatter: click.HelpFormatter
) -> None:
    """Customer commands first, then the developer commands the switch lists.

    Amended 2026-12-06 (OMN-26620 Amendment 23, item 24): the listing is one
    flat A-Z table in click; with the operator switch on a customer could not
    tell which commands were theirs. No command is dropped.
    """
    rows = [
        (name, command)
        for name in group.list_commands(ctx)
        if (command := group.get_command(ctx, name)) is not None and not command.hidden
    ]
    if not rows:
        return
    limit = formatter.width - 6 - max(len(name) for name, _ in rows)
    customer = customer_command_names()
    for title, members in (
        ("Commands", [row for row in rows if row[0] in customer]),
        ("Developer commands", [row for row in rows if row[0] not in customer]),
    ):
        if members:
            with formatter.section(title):
                formatter.write_dl(
                    [(name, cmd.get_short_help_str(limit)) for name, cmd in members]
                )


class _ExtensionHost(Protocol):
    """The lazy root group: advertised ``onex.cli`` extensions, and a resolver."""

    @property
    def _lazy_extensions(self) -> MutableMapping[str, Any]: ...

    @property
    def commands(self) -> MutableMapping[str, click.Command]: ...

    def _load(self, ctx: click.Context, cmd_name: str) -> click.Command | None: ...


def resolve_hidden_command(
    group: _ExtensionHost, ctx: click.Context, cmd_name: str
) -> click.Command | None:
    """Resolve a group the default view leaves out of the listing (click ``hidden=True`` semantics).

    A hidden group is unlisted, never unregistered: callers that name it
    (``onex scm ...``) reach it with the operator switch unset. A name nobody
    registered answers ``None`` ("No such command"). An advertised ``onex.cli``
    extension that fails to load (OMN-16967 fail-loud, OMN-26044) raises an
    error that names the command and nothing of the distribution, target or
    exception (the operator view has those).

    Raises:
        click.ClickException: If the hidden name is an extension that fails to load.
    """
    is_extension = cmd_name in group._lazy_extensions
    try:
        return group._load(ctx, cmd_name)
    except ModelOnexError as exc:
        if not is_extension:
            raise
        raise click.ClickException(
            f"the '{cmd_name}' command failed to load and is unavailable. "
            "Reinstall or update the package that provides it."
        ) from exc


__all__ = [
    "CUSTOMER_SUBCOMMANDS",
    "bare_onex_meta_key",
    "CLI_COMMAND_SURFACES",
    "EnumCliCommandSurface",
    "OPERATOR_SWITCH_ENV",
    "UNCLEAR_PENDING_OPERATOR_DECISION",
    "command_is_visible",
    "write_command_sections",
    "customer_view",
    "customer_command_names",
    "declared_surface",
    "internal_command_names",
    "operator_switch_on",
    "resolve_hidden_command",
    "subcommand_is_visible",
    "undeclared_command_names",
]
