# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-26616 AC1: a customer install does not run developer-only doctor checks."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from omnibase_core.cli import cli_doctor
from omnibase_core.doctor.checks import (
    CheckDocker,
    CheckEnvVars,
    CheckLinear,
    CheckReposSynced,
    CheckStaleWorktrees,
)
from omnibase_core.doctor.doctor_check_base import DoctorCheckBase
from omnibase_core.enums.enum_health_status_value import EnumHealthStatusValue
from omnibase_core.models.doctor.model_doctor_check_result import (
    ModelDoctorCheckResult,
)

# Every check the doctor handler names developer-only, listed here on purpose
# rather than read from the handler: a check dropped from the handler's set must
# make this test fail.
DEVELOPER_ONLY = (
    CheckDocker,
    CheckEnvVars,
    CheckLinear,
    CheckReposSynced,
    CheckStaleWorktrees,
)

# The built-in checks a customer install runs, also listed on purpose: a customer
# check that disappears, or a new built-in check that runs for customers, must fail.
CUSTOMER_CHECKS = {
    "CheckJsRuntime",
    "CheckKafka",
    "CheckPostgres",
    "CheckPythonVersion",
}

NOTICE_START = "Developer checks (Docker, Linear, repositories) are off"


def _write_config(home: Path, text: str) -> None:
    path = home / ".onex" / "config.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace every check's run() with a recorder so nothing touches the host."""
    calls: list[str] = []

    def make(cls: type[DoctorCheckBase]) -> None:
        def run(self: DoctorCheckBase) -> ModelDoctorCheckResult:
            calls.append(cls.__name__)
            return ModelDoctorCheckResult(
                name=self.check_name,
                category=self.category,
                status=EnumHealthStatusValue.HEALTHY,
                message="ok",
            )

        monkeypatch.setattr(cls, "run", run)

    for cls in cli_doctor._BUILTIN_CHECKS:
        make(cls)
    return calls


def test_customer_install_skips_developer_only_checks(
    ran: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OMNI_HOME", raising=False)
    result = CliRunner().invoke(cli_doctor.doctor, ["--json"])
    assert result.exit_code == 0, result.output
    body = json.loads(result.output)
    listed = [check["name"] for check in body["checks"]]
    for cls in DEVELOPER_ONLY:
        assert cls.__name__ not in ran, f"{cls.__name__} ran on a customer install"
        assert cls.check_name not in listed, (
            f"{cls.check_name} is in the --json check list on a customer install"
        )
    assert body["total"] == len(listed), "total counts a check that is not listed"
    assert "CheckPythonVersion" in ran


def test_omni_home_does_not_select_developer_mode(
    ran: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OMNI_HOME", str(tmp_path / "existing-developer-registry"))
    (tmp_path / "existing-developer-registry").mkdir()

    result = CliRunner().invoke(cli_doctor.doctor, ["--json"])

    assert result.exit_code == 0, result.output
    assert not set(ran) & {cls.__name__ for cls in DEVELOPER_ONLY}


def test_developer_install_still_runs_developer_only_checks(
    ran: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OMNI_HOME", raising=False)
    config_path = tmp_path / ".onex" / "config.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("install:\n  mode: developer\n")

    result = CliRunner().invoke(cli_doctor.doctor, ["--json"])

    assert result.exit_code == 0, result.output
    assert {cls.__name__ for cls in DEVELOPER_ONLY} <= set(ran)


def test_customer_install_runs_exactly_the_customer_checks(
    ran: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OMNI_HOME", raising=False)
    result = CliRunner().invoke(cli_doctor.doctor, ["--json"])
    assert result.exit_code == 0, result.output
    assert set(ran) == CUSTOMER_CHECKS


def test_an_invalid_unrelated_setting_keeps_developer_mode(
    ran: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OMNI_HOME", raising=False)
    _write_config(tmp_path, "install:\n  mode: developer\nlogging:\n  level: 12345\n")
    result = CliRunner().invoke(cli_doctor.doctor, ["--json"])
    assert result.exit_code == 0, result.output
    assert {cls.__name__ for cls in DEVELOPER_ONLY} <= set(ran)


def test_omni_home_without_developer_mode_prints_one_notice(
    ran: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OMNI_HOME", str(tmp_path))
    result = CliRunner().invoke(cli_doctor.doctor, [])
    assert result.exit_code == 0, result.output
    assert result.stderr.count(NOTICE_START) == 1, result.stderr
    assert (
        "Fix: add 'install: {mode: developer}' to ~/.onex/config.yaml" in result.stderr
    )


@pytest.mark.parametrize("case", ["customer without OMNI_HOME", "developer mode saved"])
def test_no_notice_for_customers_or_saved_developer_mode(
    case: str, ran: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    if case == "customer without OMNI_HOME":
        monkeypatch.delenv("OMNI_HOME", raising=False)
    else:
        monkeypatch.setenv("OMNI_HOME", str(tmp_path))
        _write_config(tmp_path, "install:\n  mode: developer\n")
    result = CliRunner().invoke(cli_doctor.doctor, ["--json"])
    assert result.exit_code == 0, result.output
    assert NOTICE_START not in result.output
    json.loads(result.stdout)
