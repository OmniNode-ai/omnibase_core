# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A failing node result is published on its declared failure topic by default (OMN-26800).

Built from the recorded partner-adapter example run (acme CI status node, steps
12 to 15 of the adapter-guide example proof). Before OMN-26800 the routing of a
result class to its declared topic was gated on ``ONEX_MULTI_EVENT_PUBLISH_SEAM=1``;
with the variable unset a failing result was published on the SUCCESS topic and the
run read FAILED only because the result model carried ``status: failure``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from pydantic import BaseModel, ConfigDict

from omnibase_core.protocols.runtime.protocol_local_runtime_bus import (
    ProtocolLocalRuntimeBus,
)
from omnibase_core.protocols.runtime.protocol_local_runtime_callable_target import (
    ProtocolLocalRuntimeCallableTarget,
)
from omnibase_core.runtime.runtime_local_adapter import LocalRuntimeBusAdapter

_FIXTURE = json.loads(
    (
        Path(__file__).parents[2]
        / "fixtures"
        / "failure_topic_default"
        / "acme_ci_status_failing_run.json"
    ).read_text()
)


class ModelAcmeCiStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str
    ref: str
    correlation_id: str


class ModelAcmeCiStatusRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    correlation_id: str


class ModelAcmeCiStatusReadFailed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    reason: str
    correlation_id: str


class _FailingHandler:
    def handle(self, request: ModelAcmeCiStatusRequest) -> BaseModel:
        return ModelAcmeCiStatusReadFailed(
            **_FIXTURE["failing_result"], correlation_id=request.correlation_id
        )


class _FakeBus:
    def __init__(self) -> None:
        self.published: list[tuple[str, bytes]] = []

    async def publish(self, topic: str, key: object, value: bytes) -> object:
        self.published.append((topic, value))
        return None


class _FakeMsg:
    def __init__(self, value: bytes) -> None:
        self.value = value


@pytest.mark.asyncio
@pytest.mark.parametrize("seam_env", [None, "0", "1"])
async def test_failure_topic_default(
    monkeypatch: pytest.MonkeyPatch, seam_env: str | None
) -> None:
    if seam_env is None:
        monkeypatch.delenv("ONEX_MULTI_EVENT_PUBLISH_SEAM", raising=False)
    else:
        monkeypatch.setenv("ONEX_MULTI_EVENT_PUBLISH_SEAM", seam_env)
    bus = _FakeBus()
    adapter = LocalRuntimeBusAdapter(
        handler=cast(ProtocolLocalRuntimeCallableTarget, _FailingHandler()),
        handler_name="acme-ci-status",
        input_model_cls=ModelAcmeCiStatusRequest,
        # The node's single per-entry output_topic is the SUCCESS topic.
        output_topic=_FIXTURE["success_topic"],
        bus=cast(ProtocolLocalRuntimeBus, bus),
        published_events=_FIXTURE["published_events"],
    )
    await adapter.on_message(
        _FakeMsg(
            json.dumps(
                {**_FIXTURE["input"], "correlation_id": _FIXTURE["correlation_id"]}
            ).encode()
        )
    )

    topics = [topic for topic, _ in bus.published]
    assert topics == [_FIXTURE["failure_topic"]]
    assert _FIXTURE["success_topic"] not in topics
    record = json.loads(bus.published[0][1])
    assert record["status"] == "failure"
    assert record["correlation_id"] == _FIXTURE["correlation_id"]
