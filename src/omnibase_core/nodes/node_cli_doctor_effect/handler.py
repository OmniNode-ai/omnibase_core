# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Contract-bound doctor selection for customer and developer installs."""

from __future__ import annotations

import importlib
from collections.abc import Iterable

from omnibase_core.doctor.doctor_check_base import DoctorCheckBase
from omnibase_core.enums.enum_health_status_value import EnumHealthStatusValue
from omnibase_core.enums.enum_install_mode import EnumInstallMode
from omnibase_core.models.doctor.model_cli_doctor_request import ModelCliDoctorRequest
from omnibase_core.models.doctor.model_cli_doctor_result import ModelCliDoctorResult

__all__ = [
    "DEVELOPER_ONLY",
    "NodeCliDoctorEffect",
    "builtin_checks",
    "configured_install_mode",
    "default_builtin_checks",
    "developer_install",
    "node_runtime_verdict",
]

_NODE_HOW_TO_CHECK = (
    "Fix: Run `node --version` in a terminal and reinstall Node.js if that hangs."
)
_NODE_NOT_INSTALLED = "Node.js is not installed. Fix: Install Node.js."
_NODE_NO_ANSWER = f"Node.js did not answer within five seconds. {_NODE_HOW_TO_CHECK}"
_NODE_NOT_WORKING = f"Node.js is installed but running it failed. {_NODE_HOW_TO_CHECK}"


def configured_install_mode() -> EnumInstallMode:
    """Read the declared install section; absent or invalid settings mean customer."""
    from omnibase_core.doctor.checks.check_env_vars import (
        default_user_config_path,
        load_declared_user_config,
    )

    _, config = load_declared_user_config(default_user_config_path())
    if config is None:
        return EnumInstallMode.CUSTOMER
    return config.install.mode


def _check_classes() -> tuple[type[DoctorCheckBase], ...]:
    # A customer install checks what delegation, the dashboard and Claude Code need.
    # Docker, Linear, repository and worktree checks, and the check of the Linear
    # key in the user configuration, belong to a developer install.
    module = importlib.import_module("omnibase_core.doctor.checks")
    return (
        module.CheckDocker,
        module.CheckEnvVars,
        module.CheckLinear,
        module.CheckReposSynced,
        module.CheckStaleWorktrees,
    )


DEVELOPER_ONLY = frozenset(_check_classes())


def default_builtin_checks() -> list[type[DoctorCheckBase]]:
    """Return the built-in doctor check classes in registration order."""
    module = importlib.import_module("omnibase_core.doctor.checks")
    return [
        module.CheckDocker,
        module.CheckKafka,
        module.CheckPostgres,
        module.CheckLinear,
        module.CheckReposSynced,
        module.CheckStaleWorktrees,
        module.CheckEnvVars,
        module.CheckPythonVersion,
        module.CheckJsRuntime,
    ]


def node_runtime_verdict(
    version: str | None,
    error: type[BaseException] | None,
) -> tuple[EnumHealthStatusValue, str]:
    """Judge the Node.js probe in plain words, never an operating-system message.

    A missing Node.js is reported but skipped, not failed: a customer install does
    not need it to delegate or to use the dashboard.
    """
    if error is None:
        if version is not None and version:
            return (EnumHealthStatusValue.HEALTHY, version)
        return (EnumHealthStatusValue.UNHEALTHY, _NODE_NOT_WORKING)
    if error is FileNotFoundError:
        return (EnumHealthStatusValue.UNKNOWN, _NODE_NOT_INSTALLED)
    return (EnumHealthStatusValue.UNHEALTHY, _NODE_NO_ANSWER)


class NodeCliDoctorEffect:
    """Select the built-in checks and expose the install mode."""

    @staticmethod
    def developer_install(mode: EnumInstallMode | str) -> bool:
        """Only an explicit persisted developer mode enables developer checks."""
        return mode == EnumInstallMode.DEVELOPER

    def builtin_checks(
        self,
        checks: Iterable[type[DoctorCheckBase]],
        developer: bool = False,
    ) -> list[type[DoctorCheckBase]]:
        """Return only the checks the current install needs."""
        selected = list(checks)
        if not developer:
            selected = [check for check in selected if check not in DEVELOPER_ONLY]
        return selected

    def handle(self, request: ModelCliDoctorRequest) -> ModelCliDoctorResult:
        """Name the checks this install runs."""
        selected = self.builtin_checks(
            default_builtin_checks(),
            developer=request.developer,
        )
        return ModelCliDoctorResult(
            check_names=tuple(check.check_name for check in selected)
        )


def builtin_checks(
    checks: Iterable[type[DoctorCheckBase]],
    developer: bool = False,
) -> list[type[DoctorCheckBase]]:
    """Keep the CLI wrapper thin by owning the selection here."""
    return NodeCliDoctorEffect().builtin_checks(checks, developer=developer)


def developer_install(mode: EnumInstallMode | str) -> bool:
    """The same customer/developer signal for the discovery handler."""
    return NodeCliDoctorEffect.developer_install(mode)
