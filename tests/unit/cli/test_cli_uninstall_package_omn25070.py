# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""`onex uninstall` is the customer's command; core's package remover is `uninstall-package` (OMN-25070).

Failure modes, written before the change:
  customer_uninstall_collides
      omnimarket registers the customer command `onex uninstall` (AC34). While core
      keeps a built-in of that name, registering it raises the duplicate-registration
      error, so no onex can carry the customer command.
  customer_uninstall_hidden
      Registered but undeclared, `uninstall` is INTERNAL and missing from the
      customer's `onex --help`.
  package_remover_lost
      The rename must keep core's contract-package remover callable, under
      `onex uninstall-package`, still INTERNAL and still undecided.
  collision_check_weakened
      The fix must not loosen the duplicate check: an extension named after any
      remaining built-in is still refused.
"""

from __future__ import annotations

from importlib.metadata import EntryPoint

import click
import pytest
from click.testing import CliRunner

from omnibase_core.cli.cli_commands import (
    _CLI_EXTENSION_GROUP,
    _LAZY_BUILTIN_COMMANDS,
    _LazyCoreCommandGroup,
    cli,
    register_lazy_cli_extensions,
)
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.cli import model_cli_command_surface as surface

pytestmark = pytest.mark.unit

SWITCH = "ONEX_CLI_SHOW_ALL_COMMANDS"


def _probe_with(
    name: str, command: click.Command, monkeypatch: pytest.MonkeyPatch
) -> _LazyCoreCommandGroup:
    probe = _LazyCoreCommandGroup(name="probe", lazy_commands=_LAZY_BUILTIN_COMMANDS)
    monkeypatch.setattr(
        "omnibase_core.cli.cli_commands._load_extension_command",
        lambda _entry_point: command,
    )
    register_lazy_cli_extensions(
        probe, [EntryPoint(name, "x.y:customer_command", _CLI_EXTENSION_GROUP)]
    )
    return probe


def test_customer_uninstall_registers_beside_the_core_built_ins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SWITCH, raising=False)
    command = click.Command("uninstall")
    probe = _probe_with("uninstall", command, monkeypatch)
    context = click.Context(probe)
    assert probe.get_command(context, "uninstall") is command
    assert "uninstall" in probe.list_commands(context)


def test_customer_uninstall_is_a_customer_group() -> None:
    assert (
        surface.declared_surface("uninstall") is surface.EnumCliCommandSurface.CUSTOMER
    )
    assert "uninstall" in surface.customer_command_names()


def test_package_remover_answers_as_uninstall_package_and_stays_internal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SWITCH, raising=False)
    assert "uninstall" not in _LAZY_BUILTIN_COMMANDS
    assert "uninstall-package" in _LAZY_BUILTIN_COMMANDS
    result = CliRunner().invoke(cli, ["uninstall-package", "--help"])
    assert result.exit_code == 0, result.output
    assert "Uninstall an ONEX contract package" in result.output
    assert (
        surface.declared_surface("uninstall-package")
        is surface.EnumCliCommandSurface.INTERNAL
    )
    assert "uninstall-package" in surface.UNCLEAR_PENDING_OPERATOR_DECISION
    assert "uninstall-package" not in cli.list_commands(click.Context(cli))


def test_control_an_extension_named_after_a_built_in_is_still_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ModelOnexError):
        _probe_with("install", click.Command("install"), monkeypatch)
