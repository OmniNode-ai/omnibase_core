# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-26620 AC169: the customer commands built into omnibase_core fail in one plain sentence.

One behaviour test per audited place (~/scratch/w5-core-audit.md). Each plants a failure that
carries a distinctive raw text (an exception text, an errno, a path, a secret) and asserts the
person sees none of it, sees a "Fix:" line, and that support can read the raw text in
~/.onex/logs/onex.log.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, NoReturn, cast

import click
import pytest
from click.testing import CliRunner, Result

from omnibase_core.cli.cli_commands import (
    _LazyCoreCommandGroup,
    cli,
)
from omnibase_core.doctor.checks.check_docker import CheckDocker
from omnibase_core.doctor.checks.check_kafka import CheckKafka
from omnibase_core.doctor.checks.check_linear import CheckLinear
from omnibase_core.doctor.checks.check_repos_synced import CheckReposSynced
from omnibase_core.doctor.doctor_check_base import DoctorCheckBase
from omnibase_core.doctor.doctor_registry import DoctorRegistry
from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError

RAW = "RAWTEXT_7f3a"
RAW_PATH = "/private/leak_7f3a/secret.py"
MARK = "marker_7f3a"

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def person_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh home folder, so the log and the shown paths are the test's own."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("ONEX_SRC_DIR", raising=False)
    return home


def _log(home: Path) -> str:
    log = home / ".onex" / "logs" / "onex.log"
    return log.read_text() if log.exists() else ""


def _raw_os_error() -> OSError:
    return OSError(13, f"{RAW} Permission denied", RAW_PATH)


def _assert_plain(result: Result, *, home: Path, extra: tuple[str, ...] = ()) -> None:
    shown = result.output
    for leak in (
        RAW,
        RAW_PATH,
        "Errno",
        "Traceback",
        "OSError",
        "ImportError",
        "ModelOnexError",
        str(home),
        *extra,
    ):
        assert leak not in shown, f"{leak!r} shown: {shown}"
    assert "Fix:" in shown, shown
    assert result.exit_code == 1, shown


# ---- validate ----------------------------------------------------------------------------


def test_v1_validate_without_a_folder_names_no_path(
    tmp_path: Path, person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ONEX_SRC_DIR", RAW_PATH)
    result = CliRunner().invoke(cli, ["validate"])
    _assert_plain(result, home=person_home)


def test_v2_validate_missing_folder_shows_no_parser_message(
    person_home: Path,
) -> None:
    result = CliRunner().invoke(cli, ["validate", RAW_PATH])
    _assert_plain(result, home=person_home, extra=("Invalid value", "does not exist"))


def _suite_raising(error: Exception, monkeypatch: pytest.MonkeyPatch) -> None:
    import omnibase_core.validation.validator_cli as module

    def _boom(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise error

    monkeypatch.setattr(module.ServiceValidationSuite, "run_all_validations", _boom)


def test_v3_validate_onex_error_text_not_shown(
    tmp_path: Path, person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _suite_raising(
        ModelOnexError(
            f"{RAW} at {RAW_PATH}", error_code=EnumCoreErrorCode.VALIDATION_ERROR
        ),
        monkeypatch,
    )
    result = CliRunner().invoke(cli, ["validate", str(tmp_path)])
    _assert_plain(result, home=person_home)
    assert RAW in _log(person_home)


def test_v4_validate_unexpected_error_text_not_shown(
    tmp_path: Path, person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _suite_raising(_raw_os_error(), monkeypatch)
    result = CliRunner().invoke(cli, ["validate", str(tmp_path)])
    _assert_plain(result, home=person_home, extra=("Unexpected error",))
    assert RAW in _log(person_home)


# ---- info --------------------------------------------------------------------------------


def test_i1_info_package_list_failure_text_not_shown(
    person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.metadata as metadata

    def _boom() -> NoReturn:
        raise ImportError(f"{RAW} {RAW_PATH}")

    monkeypatch.setattr(metadata, "distributions", _boom)
    result = CliRunner().invoke(cli, ["--verbose", "info"])
    assert result.exit_code == 0, result.output
    assert RAW not in result.output and RAW_PATH not in result.output
    assert "Fix:" in result.output
    assert RAW in _log(person_home)


# ---- delegate, node, skill: core's loader ------------------------------------------------


class _BrokenExtension:
    name = "delegate"
    value = "somewhere.module:command"
    group = "onex.cli"
    dist = None

    def load(self) -> NoReturn:
        raise ImportError(f"{RAW} {RAW_PATH}")


def test_e1_extension_that_fails_to_load_is_plain(
    person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ONEX_CLI_SHOW_ALL_COMMANDS", raising=False)
    root = _LazyCoreCommandGroup(name="onex")
    cast(Any, root)._lazy_extensions["delegate"] = _BrokenExtension()
    result = CliRunner().invoke(root, ["delegate"])
    _assert_plain(result, home=person_home, extra=("somewhere.module",))
    assert RAW in _log(person_home)


# ---- doctor ------------------------------------------------------------------------------


def _raising_run(error: BaseException) -> Any:
    def _run(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise error

    return _run


def _assert_check_plain(message: str) -> None:
    for leak in (RAW, RAW_PATH, MARK, "Errno", "timed out after", "curl"):
        assert leak not in message, f"{leak!r} shown: {message}"
    assert "Fix:" in message, message


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(2, f"{RAW} No such file or directory", RAW_PATH),
        subprocess.TimeoutExpired(["docker", RAW], 5),
    ],
    ids=["not-installed", "timeout"],
)
def test_d1_doctor_docker_failure_text_not_shown(
    error: BaseException, monkeypatch: pytest.MonkeyPatch
) -> None:
    import omnibase_core.doctor.checks.check_docker as module

    monkeypatch.setattr(module.subprocess, "run", _raising_run(error))
    _assert_check_plain(CheckDocker().run().message)


def test_d2_doctor_linear_failure_does_not_show_the_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import omnibase_core.doctor.checks.check_linear as module

    monkeypatch.setenv("LINEAR_API_KEY", MARK)
    error = subprocess.TimeoutExpired(
        ["curl", "-H", f"Authorization: {MARK}", "https://api.linear.app"], 10
    )
    monkeypatch.setattr(module.subprocess, "run", _raising_run(error))
    _assert_check_plain(CheckLinear().run().message)


def test_d3_doctor_kafka_bad_port_shows_no_parser_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", f"host:{RAW}")
    message = CheckKafka().run().message
    _assert_check_plain(message)
    assert "non-numeric" not in message


def test_d4_doctor_repos_synced_names_no_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = tmp_path / "gone_7f3a"
    monkeypatch.setenv("OMNI_HOME", str(gone))
    message = CheckReposSynced().run().message
    assert str(gone) not in message and "gone_7f3a" not in message
    assert "Fix:" in message, message


class _CrashingCheck(DoctorCheckBase):
    check_id = "crashing"
    check_name = "Crashing"
    category = CheckDocker.category

    def run(self) -> NoReturn:
        raise RuntimeError(f"{RAW} {RAW_PATH}")


def test_d5_doctor_check_that_raises_anything_is_plain(person_home: Path) -> None:
    registry = DoctorRegistry()
    registry.register(_CrashingCheck)
    (result,) = registry.run_all()
    _assert_check_plain(result.message)
    assert RAW in _log(person_home)


# ---- init --------------------------------------------------------------------------------


def test_n1_init_config_exists_shows_home_as_tilde(person_home: Path) -> None:
    runner = CliRunner()
    assert runner.invoke(cli, ["init", "--user-config"]).exit_code == 0
    result = runner.invoke(cli, ["init", "--user-config"])
    _assert_plain(result, home=person_home)
    assert "~/.onex/config.yaml" in result.output


def test_n2_init_unmigratable_config_text_not_shown(
    person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import omnibase_core.cli.cli_init as module

    runner = CliRunner()
    assert runner.invoke(cli, ["init", "--user-config"]).exit_code == 0

    def _boom(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise ModelOnexError(
            f"{RAW} {RAW_PATH}", error_code=EnumCoreErrorCode.VALIDATION_ERROR
        )

    monkeypatch.setattr(module, "migrate_user_config_file", _boom)
    result = runner.invoke(cli, ["init", "--user-config", "--force"])
    _assert_plain(result, home=person_home)
    assert RAW in _log(person_home)


def test_n3_init_existing_folder_names_no_path(
    tmp_path: Path, person_home: Path
) -> None:
    (tmp_path / "proj" / "keep").mkdir(parents=True)
    result = CliRunner().invoke(cli, ["init", "proj", "--path", str(tmp_path)])
    _assert_plain(result, home=person_home, extra=(str(tmp_path),))
    assert "proj" in result.output


def test_n4_init_write_failure_text_not_shown(
    tmp_path: Path, person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise _raw_os_error()

    monkeypatch.setattr(Path, "write_text", _boom)
    result = CliRunner().invoke(cli, ["init", "proj", "--path", str(tmp_path)])
    _assert_plain(result, home=person_home, extra=(str(tmp_path),))
    assert RAW in _log(person_home)


# ---- new ---------------------------------------------------------------------------------


def _project(root: Path, *, package: bool = True) -> Path:
    project = root / "my_project"
    project.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "t"\n\n[project.entry-points."onex.nodes"]\n'
    )
    (project / "src").mkdir()
    if package:
        (project / "src" / "my_project" / "nodes").mkdir(parents=True)
        (project / "src" / "my_project" / "__init__.py").write_text("")
    return project


def test_w1_new_without_a_package_names_no_path(
    tmp_path: Path, person_home: Path
) -> None:
    project = _project(tmp_path, package=False)
    result = CliRunner().invoke(
        cli, ["new", "node", "thing", "--project-root", str(project)]
    )
    _assert_plain(result, home=person_home, extra=(str(tmp_path),))


def test_w2_new_existing_node_names_no_path(tmp_path: Path, person_home: Path) -> None:
    project = _project(tmp_path)
    args = ["new", "node", "thing", "--project-root", str(project)]
    assert CliRunner().invoke(cli, args).exit_code == 0
    result = CliRunner().invoke(cli, args)
    _assert_plain(result, home=person_home, extra=(str(tmp_path),))
    assert "thing" in result.output


def test_w3_new_write_failure_text_not_shown(
    tmp_path: Path, person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)

    def _boom(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise _raw_os_error()

    monkeypatch.setattr(Path, "write_text", _boom)
    result = CliRunner().invoke(
        cli, ["new", "node", "thing", "--project-root", str(project)]
    )
    _assert_plain(result, home=person_home, extra=(str(tmp_path),))
    assert RAW in _log(person_home)


def test_failures_are_click_exceptions_not_tracebacks() -> None:
    """The helper stops a command with a ClickException (exit 1), never a bare exception."""
    from omnibase_core.models.cli import model_cli_failure as _fail

    error = _fail.failure("info_packages", command="info", detail=RAW)
    assert isinstance(error, click.ClickException)
    assert RAW not in error.message


def test_permission_error_on_a_home_path_stays_in_the_log(
    person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import omnibase_core.cli.cli_init as module

    config = person_home / ".onex" / "config.yaml"

    def _denied(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise PermissionError(13, "Permission denied", str(config))

    monkeypatch.setattr(module, "_ensure_state_dirs", _denied)
    result = CliRunner().invoke(cli, ["init", "--user-config"])
    _assert_plain(result, home=person_home, extra=("13", "Permission denied"))
    assert str(config) in _log(person_home)
