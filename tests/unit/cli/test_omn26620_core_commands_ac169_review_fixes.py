# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""AC169 review fixes: what the first review of the core commands found (OMN-26620).

Failure modes each test catches: a credential shape the log redaction lets through, or
redaction that damages ordinary text; a built-in command whose module cannot be imported ending
in a traceback with the raw import text; onex run-node's contract lookup showing a folder, a
module path or an object representation; the Kafka doctor check showing the raised text; a failed
check or health line with no fix; the doctor stopping before its first check because the handler
module could not be imported.

Values below are built at run time and are plain words, never secret-shaped.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import click
import pytest
from click.testing import CliRunner

from omnibase_core.cli import cli_commands, cli_node
from omnibase_core.doctor.checks.check_kafka import CheckKafka
from omnibase_core.doctor.checks.check_postgres import CheckPostgres
from omnibase_core.doctor.checks.check_stale_worktrees import CheckStaleWorktrees
from omnibase_core.doctor.doctor_check_base import DoctorCheckBase
from omnibase_core.doctor.doctor_registry import DoctorRegistry
from omnibase_core.enums.enum_doctor_category import EnumDoctorCategory
from omnibase_core.enums.enum_health_status_value import EnumHealthStatusValue
from omnibase_core.models.cli.model_cli_failure import redact
from omnibase_core.models.doctor.model_doctor_check_result import (
    ModelDoctorCheckResult,
)
from omnibase_core.nodes.node_cli_commands_effect.handler import (
    NodeCliCommandsEffect,
)

pytestmark = pytest.mark.unit

VALUE = "-".join(["plain", "value", str(7)])
RAW = "".join(["RAW", "TEXT", "_", str(7)])
RAW_PATH = "/" + "/".join(["private", "leak_" + str(7), "secret.py"])


@pytest.fixture(autouse=True)
def person_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("ONEX_SRC_DIR", raising=False)
    return home


def _log(home: Path) -> str:
    log = home / ".onex" / "logs" / "onex.log"
    return log.read_text() if log.exists() else ""


# ---- 1. redaction ----------------------------------------------------------------------------


def test_redact_removes_credential_shapes_and_keeps_ordinary_text() -> None:
    shapes = [
        f"LINEAR_API_KEY={VALUE}",
        f"export MY_SECRET_TOKEN={VALUE}",
        f"DATABASE_URL=postgresql://someone:{VALUE}@host/db",
        f"https://someone:{VALUE}@host/path",
        f"--password {VALUE}",
        f"--api-key {VALUE} --other",
        f"--token={VALUE}",
        f"password={VALUE}",
        f"Authorization: Bearer {VALUE}",
        f"curl -H 'Authorization: {VALUE}' https://host",
    ]
    leaked = [shape for shape in shapes if VALUE in redact(shape)]
    assert leaked == []
    ordinary = [
        "OSError: [Errno 13] Permission denied: '/var/data/.onex/config.yaml'",
        "connect to http://host:8080/path failed",
        "the token count was 5",
        "RuntimeError: could not finish",
    ]
    for text in ordinary:
        assert redact(text) == text
    # The name of the setting stays, so support can tell which one it was.
    assert "LINEAR_API_KEY" in redact(f"LINEAR_API_KEY={VALUE}")


def test_a_crashing_check_keeps_no_credential_in_the_log(
    person_home: Path,
) -> None:
    class Crashing(DoctorCheckBase):
        check_id = "crashing_7"
        category = EnumDoctorCategory.SERVICES
        check_name = "Crashing"

        def run(self) -> ModelDoctorCheckResult:
            raise RuntimeError(f"{RAW} LINEAR_API_KEY={VALUE}")

    registry = DoctorRegistry()
    registry.register(Crashing)
    results = registry.run_all()
    assert "RuntimeError" in _log(person_home)
    assert VALUE not in _log(person_home)
    assert RAW not in results[0].message


# ---- 2. a built-in command that cannot be imported -------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        ("omnibase_core.cli.cli_doesnotexist_7", "doctor"),
        ("omnibase_core.cli.cli_user_config", "no_such_attribute_7"),
    ],
)
def test_a_builtin_that_cannot_be_imported_is_plain(
    target: tuple[str, str],
    person_home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ONEX_CLI_SHOW_ALL_COMMANDS", raising=False)
    # A fresh group: the shared one may already hold the real doctor command.
    group = cli_commands._LazyCoreCommandGroup(
        name="probe", lazy_commands={"doctor": target}
    )
    result = CliRunner().invoke(group, ["doctor"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "could not start" in result.output
    for leak in ("ModuleNotFoundError", "No module named", "cli_doesnotexist_7"):
        assert leak not in result.output
    assert "cli_doesnotexist_7" in _log(person_home) or "no_such_attribute_7" in _log(
        person_home
    )


# ---- 3. the contract lookup behind onex run-node ---------------------------------------------


class _Dist:
    name = "some-dist"

    def __repr__(self) -> str:
        return "<PathDistribution object at 0x7f>"


class _EntryPoint:
    def __init__(self, name: str, value: str) -> None:
        self.name, self.value, self.dist = name, value, _Dist()


def _lookup(monkeypatch: pytest.MonkeyPatch, points: list[_EntryPoint]) -> None:
    monkeypatch.setattr(cli_node, "entry_points", lambda group: points)


def _lookup_message(name: str) -> str:
    with pytest.raises(click.ClickException) as raised:
        cli_node._resolve_packaged_contract(name)
    return raised.value.message


def test_two_nodes_with_one_name_show_no_object_representation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _lookup(monkeypatch, [_EntryPoint("thing", "a.b:x"), _EntryPoint("thing", "c.d:y")])
    message = _lookup_message("thing")
    assert "object at" not in message
    assert "PathDistribution" not in message
    assert "Fix:" in message


def test_a_node_module_that_cannot_be_found_shows_no_module_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _lookup(monkeypatch, [_EntryPoint("thing", "omnibase_core_missing_7.mod:x")])
    message = _lookup_message("thing")
    assert "omnibase_core_missing_7" not in message
    assert "Fix:" in message


def test_a_node_without_a_contract_shows_no_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "pkg_without_contract_7"
    package.mkdir()
    (package / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    _lookup(monkeypatch, [_EntryPoint("thing", "pkg_without_contract_7:x")])
    message = _lookup_message("thing")
    assert str(tmp_path) not in message
    assert "pkg_without_contract_7" not in message
    assert "Fix:" in message


# ---- 4. the Kafka check ----------------------------------------------------------------------


def test_the_kafka_check_shows_a_fixed_sentence_and_logs_the_raised_text(
    person_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import omnibase_core.doctor.checks.check_kafka as module

    def _raising() -> Any:
        raise ValueError(f"{RAW} {RAW_PATH}")

    monkeypatch.setattr(module, "_parse_kafka_bootstrap", _raising)
    message = CheckKafka().run().message
    assert RAW not in message
    assert RAW_PATH not in message
    assert "Fix:" in message
    assert RAW in _log(person_home)


# ---- 5. every failure ends with its fix ------------------------------------------------------


def test_every_unreachable_or_degraded_check_ends_with_its_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import omnibase_core.doctor.checks.check_kafka as kafka_module
    import omnibase_core.doctor.checks.check_postgres as postgres_module
    import omnibase_core.doctor.checks.check_stale_worktrees as worktrees_module
    import omnibase_core.nodes.node_cli_commands_effect.handler as health_module

    def _refused(*_args: Any, **_kwargs: Any) -> Any:
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(kafka_module.socket, "create_connection", _refused)
    monkeypatch.setattr(postgres_module.socket, "create_connection", _refused)
    monkeypatch.setattr(health_module.socket, "create_connection", _refused)
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "somehost:19092")
    monkeypatch.setattr(
        postgres_module.ModelPostgresProbeConfig,
        "from_overlay",
        classmethod(lambda cls: cls(host="somehost", port=5432)),
        raising=False,
    )
    for index in range(12):
        (tmp_path / f"ticket_{index}").mkdir()
    monkeypatch.setattr(worktrees_module, "_get_worktree_root", lambda: tmp_path)
    shown = {
        "kafka": CheckKafka().run().message,
        "postgres": CheckPostgres().run().message,
        "worktrees": CheckStaleWorktrees().run().message,
        "health": NodeCliCommandsEffect.check_kafka_reachable("somehost:19092")[1],
    }
    assert {name: text for name, text in shown.items() if "Fix:" not in text} == {}
    assert "somehost:19092" in shown["health"]


# ---- 6. the doctor does not depend on the handler import until a check crashes ---------------


def test_the_doctor_runs_its_checks_when_the_handler_module_cannot_be_imported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import omnibase_core.doctor.doctor_registry as module

    class Fine(DoctorCheckBase):
        check_id = "fine_7"
        category = EnumDoctorCategory.SERVICES
        check_name = "Fine"

        def run(self) -> ModelDoctorCheckResult:
            return ModelDoctorCheckResult(
                name=self.check_name,
                category=self.category,
                status=EnumHealthStatusValue.HEALTHY,
                message="ok",
                duration_ms=1,
            )

    class Crashing(DoctorCheckBase):
        check_id = "crashing_8"
        category = EnumDoctorCategory.SERVICES
        check_name = "Crashing"

        def run(self) -> ModelDoctorCheckResult:
            raise RuntimeError(RAW)

    def _no_import(name: str, *args: Any) -> Any:
        raise ImportError(f"{RAW} cannot import {name}")

    monkeypatch.setattr(module.importlib, "import_module", _no_import)
    registry = DoctorRegistry()
    registry.register(Fine)
    registry.register(Crashing)
    results = registry.run_all()
    by_name = {result.name: result for result in results}
    assert by_name["Fine"].message == "ok"
    assert "Fix:" in by_name["Crashing"].message
    assert RAW not in by_name["Crashing"].message
