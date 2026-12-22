# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The K6 literal families under the validator runtime, in memory and on the overlay (OMN-21537).

The ticket's own violation fixtures run twice on one commit: on the in-memory default and with
the Redpanda overlay, bound here to a recording bus because a unit test never reaches a broker.
The runtime builds the validator with no arguments, so the organisation, the registry
repositories and the lab hosts must reach the families G, P and H from their declared homes.
The lab host vocabulary is planted in a temporary workspace root. The live-broker run of the
same set is ``tests/integration/validation/lab``.
"""

from __future__ import annotations

import ast
import asyncio
import json
import shutil
import types
from pathlib import Path
from typing import cast

import pytest

from omnibase_core.event_bus import event_bus_inmemory
from omnibase_core.event_bus.event_bus_inmemory import EventBusInmemory
from omnibase_core.models.container.model_onex_container import ModelONEXContainer
from omnibase_core.models.event_bus.model_event_message import ModelEventMessage
from omnibase_core.models.nodes.validation_report_write.model_validator_runtime_bus import (
    ModelValidatorRuntimeBus,
)
from omnibase_core.models.nodes.validation_report_write.model_validator_runtime_overlay import (
    ModelValidatorRuntimeOverlay,
)
from omnibase_core.models.validation.model_validator_run_event import (
    ModelValidatorRunEvent,
)
from omnibase_core.nodes.node_validation_report_write_effect import (
    handler_validator_runtime_overlay,
    runtime_validator_run,
)
from omnibase_core.nodes.node_validation_report_write_effect.handler import (
    NodeValidationReportWriteEffect,
)
from omnibase_core.nodes.node_validation_report_write_effect.handler_validator_runtime_overlay import (
    HandlerValidatorRuntimeOverlay,
)
from omnibase_core.validation.checker_handler_di import (
    ModelHandlerDiModuleFact,
    check_module,
)
from omnibase_core.validation.validator_handler_di import ValidatorHandlerDi
from omnibase_core.validation.validator_hardcoded_model_literals import (
    ValidatorHardcodedModelLiterals,
)

pytestmark = pytest.mark.unit

_NODE = Path(handler_validator_runtime_overlay.__file__).resolve().parent
_INMEMORY = _NODE / "overlays/validator_runtime.inmemory.overlay.yaml"
_REDPANDA = _NODE / "overlays/validator_runtime.redpanda.overlay.yaml"
_ROOT = Path(__file__).resolve().parents[4]
_FIXTURES = _ROOT / "tests/fixtures/validation/hardcoded_model_literals"
_GOLDEN = _FIXTURES / "golden_hardcoded_model_literals.json"
_NORMALISED = "<normalised>"
_BROKER_ENV = "KAFKA_BOOTSTRAP_SERVERS"
_BROKER = "broker-fixture:9092"
_RUN_TOPIC = HandlerValidatorRuntimeOverlay().settings().run_topic
_VOCABULARY = """\
schema_version: 1
retired_values: ["198.51.100.9:8101"]
lab_host_names: ["h201", "h202"]
"""


class _RecordingBus:
    """Stands in for the broker bus the Redpanda overlay names; records what is published."""

    published: list[tuple[str, bytes | None, bytes]] = []

    @classmethod
    def from_bootstrap(cls, bootstrap: str) -> _RecordingBus:
        return cls()

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def publish(self, topic: str, key: bytes | None, value: bytes) -> None:
        self.published.append((topic, key, value))


@pytest.fixture(autouse=True)
def _planted_vocabulary(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path_factory.mktemp("workspace")
    (root / "vocabularies").mkdir()
    (root / "vocabularies/hardcoded_model_config_lab_denylist.yaml").write_text(
        _VOCABULARY, encoding="utf-8"
    )
    monkeypatch.setenv("ONEX_WORKSPACE_CONFIG_ROOT", str(root))


def _violations() -> list[Path]:
    """The violation fixtures that hold under the declared organisation.

    One fixture names the example organisation the checker unit tests inject, so it is
    clean under the organisation the repository layer contract declares.
    """
    return sorted(
        path
        for path in _FIXTURES.glob("violation_*")
        if path.name != "violation_literal_first_party_url_literal.py"
    )


def _stage(root: Path) -> list[str]:
    """Copy the violation fixtures to ``root/src/pkg``; return their relative paths."""
    target = root / "src/pkg"
    target.mkdir(parents=True)
    paths = []
    for source in _violations():
        shutil.copy(source, target / source.name)
        paths.append(f"src/pkg/{source.name}")
    return paths


def _normalised(path: Path) -> dict[str, object]:
    report = json.loads(path.read_text(encoding="utf-8"))
    report["report_id"] = _NORMALISED
    report["provenance"]["generated_at"] = _NORMALISED
    return cast(dict[str, object], report)


def _golden() -> dict[str, object]:
    return cast(dict[str, object], json.loads(_GOLDEN.read_text(encoding="utf-8")))


def _run(
    overlay_path: Path,
    report: Path,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[type], int]:
    """Run the runtime over the staged set; return what its container resolved."""
    monkeypatch.chdir(root)
    resolved: list[type] = []

    def _factory(overlay: ModelValidatorRuntimeOverlay) -> ModelONEXContainer:
        container = runtime_validator_run.build_validator_container(overlay)
        real = container.get_service

        def _spy(protocol_type: type, service_name: str | None = None) -> object:
            resolved.append(protocol_type)
            return real(protocol_type, service_name)

        monkeypatch.setattr(container, "get_service", _spy)
        return container

    exit_code = runtime_validator_run.main(
        ValidatorHardcodedModelLiterals,
        [*_stage(root), "--report-json", str(report), "--overlay", str(overlay_path)],
        _factory,
    )
    return resolved, exit_code


def test_families_o_g_f_p_s_h_b_runtime_report_refuses_every_violation_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = tmp_path / "report.json"
    _run(_INMEMORY, report, tmp_path, monkeypatch)

    findings = json.loads(report.read_text(encoding="utf-8"))["findings"]
    refused = {f["location"].rsplit(":", 1)[0] for f in findings}
    assert refused == {f"src/pkg/{p.name}" for p in _violations()}
    assert {f["rule_id"] for f in findings} == {
        rule.rule_id for rule in ValidatorHardcodedModelLiterals().contract.rules
    }


def test_the_in_memory_run_equals_the_golden_report_and_one_run_event_is_observed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listened: list[ModelEventMessage] = []

    async def _record(message: ModelEventMessage) -> None:
        listened.append(message)

    bus = EventBusInmemory()
    asyncio.run(bus.subscribe(_RUN_TOPIC, on_message=_record, group_id="listener"))
    monkeypatch.setattr(event_bus_inmemory, "EventBusInmemory", lambda: bus)

    report = tmp_path / "report.json"
    resolved, exit_code = _run(_INMEMORY, report, tmp_path, monkeypatch)

    assert exit_code == 1
    assert NodeValidationReportWriteEffect in resolved
    assert ModelValidatorRuntimeBus in resolved
    assert _normalised(report) == _golden()
    written = json.loads(report.read_text(encoding="utf-8"))
    runs = [ModelValidatorRunEvent.model_validate_json(m.value) for m in listened]
    assert [run.report_ref for run in runs] == [written["report_id"]]


def test_the_redpanda_run_equals_the_golden_report_and_one_run_event_is_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    redpanda = HandlerValidatorRuntimeOverlay().load(_REDPANDA)
    module_name, _, class_name = redpanda.bus.implementation.partition(":")
    fake_module = types.SimpleNamespace(**{class_name: _RecordingBus})
    real_import = handler_validator_runtime_overlay.importlib.import_module
    monkeypatch.setattr(
        handler_validator_runtime_overlay.importlib,
        "import_module",
        lambda name: fake_module if name == module_name else real_import(name),
    )
    monkeypatch.setenv(_BROKER_ENV, _BROKER)
    _RecordingBus.published = []

    report = tmp_path / "report.json"
    _resolved, exit_code = _run(_REDPANDA, report, tmp_path, monkeypatch)

    assert exit_code == 1
    assert _normalised(report) == _golden()
    written = json.loads(report.read_text(encoding="utf-8"))
    runs = [
        ModelValidatorRunEvent.model_validate_json(value)
        for topic, _key, value in _RecordingBus.published
        if topic == _RUN_TOPIC
    ]
    assert [run.report_ref for run in runs] == [written["report_id"]]


def test_runtime_module_has_no_call_site_construction() -> None:
    """The K1 call_site_construction rule reports nothing on the runtime module."""
    path = Path(runtime_validator_run.__file__).resolve()
    rule = next(
        r
        for r in ValidatorHandlerDi().contract.rules
        if r.rule_id == "call_site_construction"
    )
    fact = ModelHandlerDiModuleFact(
        path.relative_to(_ROOT).as_posix(), path.read_text(encoding="utf-8")
    )
    assert check_module(fact, {rule.rule_id: rule}) == ()
    calls = [
        n.func for n in ast.walk(ast.parse(fact.source)) if isinstance(n, ast.Call)
    ]
    assert not any(
        isinstance(n, ast.Name) and n.id == "ValidatorHardcodedModelLiterals"
        for n in calls
    )
