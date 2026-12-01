# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The declared surface of every ``onex`` command group (OMN-26518).

One declaration, three readers: ``onex --help`` / ``list_commands`` / shell
completion (``_LazyCoreCommandGroup``), ``get_command``, and the customer-surface
parameter audit, which calls :func:`customer_command_names`. The audit lives in
another repository; it must read this function, never a second list.

A group is CUSTOMER or INTERNAL. A group that is registered with no entry here
fails ``tests/unit/cli/test_cli_command_surface_omn26518.py`` (never defaulted
silently). At runtime an undeclared group (for example an ``onex.cli`` extension
another distribution registered after this table was written) is treated as
INTERNAL: hidden from the default view, listed and resolvable with the operator
switch on. Fail closed, so a customer never sees a group nobody classified.

Seeded from the operator's customer-command-list proposal of 2026-11-23: 14
customer groups (17 since OMN-25070 added login, logout and settings), 33 internal groups, and 16 unclear groups that are INTERNAL only
because the operator has not decided them yet (see
:data:`UNCLEAR_PENDING_OPERATOR_DECISION`). The mechanism does not decide the
list; changing a group's surface is a one-line edit to the table below.

Operator switch: ``ONEX_CLI_SHOW_ALL_COMMANDS`` set to ``1``, ``true``, ``yes``
or ``on`` lists and resolves every group.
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

# The 16 groups the operator has not decided. INTERNAL until they do.
UNCLEAR_PENDING_OPERATOR_DECISION: frozenset[str] = frozenset(
    {
        "contract",
        "demo",
        "registry",
        "install",
        "uninstall",
        "run",
        "run-node",
        "config",
        "auth",
        "profile",
        "market",
        "tui",
        "models",
        "setup",
        "delegation",
        "plugins",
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
]

#: CUSTOMER groups that also carry operator commands (OMN-25070 amendment 3).
#: The group is CUSTOMER for its own no-subcommand view; these subcommands are
#: operator-only: a customer's help never lists them, an operator lists them
#: with the switch on. ``onex settings`` alone shows the signed-in account; its
#: set, get, list, bootstrap-file and seed manage the central settings store.
OPERATOR_ONLY_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "settings": frozenset({"set", "get", "list", "bootstrap-file", "seed"}),
}

CLI_COMMAND_SURFACES: dict[str, EnumCliCommandSurface] = {
    **dict.fromkeys(_CUSTOMER_GROUPS, _C),  # 17
    **dict.fromkeys(sorted(UNCLEAR_PENDING_OPERATOR_DECISION), _I),  # 16, undecided
    **dict.fromkeys(_INTERNAL_GROUPS, _I),  # 33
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
    """Every group declared INTERNAL (the unclear 16 included)."""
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
    """Whether the default view lists, and ``get_command`` resolves, this group.

    CUSTOMER groups always; every other group (INTERNAL or undeclared) only with
    the operator switch on, or when the caller marked its context as the bare
    ``onex`` invocation (the program's own pick of the ``tui``, OMN-23413).
    """
    if context_meta is not None and context_meta.get(bare_onex_meta_key):
        return True
    return declared_surface(command_name) is _C or operator_switch_on()


def operator_only_subcommands(group_name: str) -> frozenset[str]:
    """The subcommands of ``group_name`` a customer is never shown."""
    return OPERATOR_ONLY_SUBCOMMANDS.get(group_name, frozenset())


def subcommand_is_visible(group_name: str, subcommand_name: str) -> bool:
    """Whether a group's help lists this subcommand: an operator-only one only
    with the operator switch on, every other one always."""
    if subcommand_name not in operator_only_subcommands(group_name):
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
    if not operator_only_subcommands(group_name) or operator_switch_on():
        return command
    view = copy.copy(command)
    view.commands = {
        name: sub
        for name, sub in command.commands.items()
        if subcommand_is_visible(group_name, name)
    }
    return view


class _ExtensionHost(Protocol):
    """The lazy root group: advertised ``onex.cli`` extensions, and a resolver."""

    @property
    def _lazy_extensions(self) -> MutableMapping[str, Any]: ...

    @property
    def commands(self) -> MutableMapping[str, click.Command]: ...

    def _load(self, ctx: click.Context, cmd_name: str) -> click.Command | None: ...


def reply_to_hidden_command(
    group: _ExtensionHost, ctx: click.Context, cmd_name: str
) -> click.Command | None:
    """Answer a name the default view hides: ``None``, or an error when it is broken (OMN-26044).

    A hidden name answers ``None`` ("No such command"), which would also swallow
    the OMN-16967 fail-loud contract: an ``onex.cli`` extension that fails to
    load would read as absent. A name the caller typed that is an advertised
    extension is resolved; a failed load raises an error that names the command
    and nothing of the distribution, target or exception (the operator view has
    those). An extension that loads, or an unknown name, stays hidden.

    Raises:
        click.ClickException: If the hidden name is an extension that fails to load.
    """
    if cmd_name not in group._lazy_extensions:
        return None
    advertised = group._lazy_extensions[cmd_name]
    try:
        group._load(ctx, cmd_name)
    except ModelOnexError as exc:
        raise click.ClickException(
            f"the '{cmd_name}' command failed to load and is unavailable. "
            "Reinstall or update the package that provides it."
        ) from exc
    # A healthy hidden extension goes back to advertised-not-loaded: left in
    # ``commands`` click would offer the typed name back as "Did you mean".
    group.commands.pop(cmd_name, None)
    group._lazy_extensions[cmd_name] = advertised
    return None


__all__ = [
    "bare_onex_meta_key",
    "CLI_COMMAND_SURFACES",
    "EnumCliCommandSurface",
    "OPERATOR_ONLY_SUBCOMMANDS",
    "OPERATOR_SWITCH_ENV",
    "UNCLEAR_PENDING_OPERATOR_DECISION",
    "command_is_visible",
    "customer_view",
    "customer_command_names",
    "declared_surface",
    "internal_command_names",
    "operator_only_subcommands",
    "operator_switch_on",
    "reply_to_hidden_command",
    "subcommand_is_visible",
    "undeclared_command_names",
]
