# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The K6 literal runtime on a live broker through an overlay, observed by a run-id consumer (OMN-21537, KC-c).

Run on a lab host with ``--validator-runtime-overlay`` naming the overlay file. The runtime
runs as a child process with ``--overlay`` over the ticket's violation fixtures; this test
consumes the run-event topic through the bus the same overlay binds, filters by the run id the
report carries, and compares the report to the committed golden report after normalising run id
and timestamps.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol, cast

import pytest

from omnibase_core.models.event_bus.model_event_message import ModelEventMessage
from omnibase_core.models.validation.model_validator_run_event import (
    ModelValidatorRunEvent,
)
from omnibase_core.nodes.node_validation_report_write_effect import (
    runtime_validator_run,
)
from omnibase_core.nodes.node_validation_report_write_effect.handler_validator_runtime_overlay import (
    HandlerValidatorRuntimeOverlay,
)
from omnibase_core.validation.validator_hardcoded_model_literals import (
    ValidatorHardcodedModelLiterals,
)

pytestmark = pytest.mark.integration

_ROOT = Path(__file__).resolve().parents[4]
_FIXTURES = _ROOT / "tests/fixtures/validation/hardcoded_model_literals"
_GOLDEN = _FIXTURES / "golden_hardcoded_model_literals.json"
_OTHER_ORG_FIXTURE = "violation_literal_first_party_url_literal.py"
_CONSUMER_GROUP = "validator-runtime-lab-consumer-hardcoded-literals"
_WAIT_SECONDS = 30.0
_VOCABULARY = """\
schema_version: 1
retired_values: ["198.51.100.9:8101"]
lab_host_names: ["h201", "h202"]
"""


class _Consumer(Protocol):
    """The consuming half of the bus the overlay binds."""

    async def start(self) -> None: ...

    async def subscribe(
        self,
        topic: str,
        *,
        on_message: Callable[[ModelEventMessage], Awaitable[None]],
        group_id: str,
    ) -> object: ...

    async def close(self) -> None: ...


def _stage(work: Path) -> list[str]:
    """Copy the violation fixtures to ``work/src/pkg``; return their relative paths."""
    target = work / "src/pkg"
    target.mkdir(parents=True)
    paths = []
    for source in sorted(_FIXTURES.glob("violation_*")):
        if source.name == _OTHER_ORG_FIXTURE:
            continue
        shutil.copy(source, target / source.name)
        paths.append(f"src/pkg/{source.name}")
    vocabularies = work / "workspace/vocabularies"
    vocabularies.mkdir(parents=True)
    (vocabularies / "hardcoded_model_config_lab_denylist.yaml").write_text(
        _VOCABULARY, encoding="utf-8"
    )
    return paths


async def _observe(overlay_path: Path, report: Path, work: Path) -> list[str]:
    handler = HandlerValidatorRuntimeOverlay()
    bus = cast(_Consumer, handler.construct_bus(handler.load(overlay_path)))
    run_topic = handler.settings().run_topic
    seen: list[str] = []

    async def _record(message: ModelEventMessage) -> None:
        seen.append(
            ModelValidatorRunEvent.model_validate_json(message.value).report_ref
        )

    await bus.start()
    try:
        await bus.subscribe(run_topic, on_message=_record, group_id=_CONSUMER_GROUP)
        targets = _stage(work)
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            runtime_validator_run.__name__,
            f"{ValidatorHardcodedModelLiterals.__module__}:{ValidatorHardcodedModelLiterals.__name__}",
            *targets,
            "--report-json",
            str(report),
            "--overlay",
            str(overlay_path),
            cwd=work,
        )
        assert await child.wait() == 1
        run_id = json.loads(report.read_text(encoding="utf-8"))["report_id"]
        deadline = asyncio.get_running_loop().time() + _WAIT_SECONDS
        while run_id not in seen and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.2)
        return [ref for ref in seen if ref == run_id]
    finally:
        await bus.close()


@pytest.fixture(autouse=True)
def _require_live_overlay(request: pytest.FixtureRequest) -> None:
    """An explicit file launch without the lab flag skips before constructing a bus."""
    if not request.config.getoption("--validator-runtime-overlay"):
        pytest.skip("pass --validator-runtime-overlay on a lab host")


def test_the_literal_families_overlay_run_matches_the_golden_report_and_one_run_event_arrives(
    tmp_path: Path, overlay_under_test: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = tmp_path / "report.json"
    work = tmp_path / "work"
    work.mkdir()
    # The child inherits it: the runtime reads the planted lab host vocabulary there.
    monkeypatch.setenv("ONEX_WORKSPACE_CONFIG_ROOT", str(work / "workspace"))
    matching = asyncio.run(_observe(overlay_under_test, report, work))

    written = json.loads(report.read_text(encoding="utf-8"))
    assert matching == [written["report_id"]]
    written["report_id"] = "<normalised>"
    written["provenance"]["generated_at"] = "<normalised>"
    assert written == cast(dict[str, object], json.loads(_GOLDEN.read_text("utf-8")))
