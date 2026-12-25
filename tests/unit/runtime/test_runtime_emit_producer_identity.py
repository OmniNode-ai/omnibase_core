# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The emit path stamps the emitting node's identity on the envelope (OMN-18717).

``ModelEventEnvelope.producer`` already exists. These tests cover the runtime
boundaries that build outbound envelopes: the single dispatch loop
(``RuntimeDispatch``) and the local bus adapter's fan-out path.
"""

from __future__ import annotations

import json
from typing import cast
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict

from omnibase_core.models.events.model_event_envelope import ModelEventEnvelope
from omnibase_core.protocols.runtime.protocol_local_runtime_bus import (
    ProtocolLocalRuntimeBus,
)
from omnibase_core.protocols.runtime.protocol_local_runtime_callable_target import (
    ProtocolLocalRuntimeCallableTarget,
)
from omnibase_core.protocols.runtime.protocol_local_runtime_message import (
    ProtocolLocalRuntimeMessage,
)
from omnibase_core.runtime.runtime_dispatch import DispatchRoute, RuntimeDispatch
from omnibase_core.runtime.runtime_envelope_router import wrap_outbound_envelope
from omnibase_core.runtime.runtime_local_adapter import LocalRuntimeBusAdapter
from omnibase_core.runtime.transport import InMemoryBroker, InMemoryTransport

IN_TOPIC = "onex.cmd.omnitest.ping.v1"
OUT_TOPIC = "onex.evt.omnitest.ping-done.v1"


class ModelPing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = 0


class ModelLocalPing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = 0
    correlation_id: str = ""


class ModelPonged(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = 0


class _FixtureNodeHandler:
    def handle(self, request: ModelPing) -> tuple[BaseModel, ...]:
        return (ModelPonged(value=request.value),)


class _RecordingBus:
    def __init__(self) -> None:
        self.published: list[bytes] = []

    async def publish(self, topic: str, key: object, value: bytes) -> None:
        self.published.append(value)


class _Msg:
    def __init__(self, value: bytes) -> None:
        self.value = value


@pytest.mark.unit
def test_wrap_outbound_envelope_records_the_supplied_producer() -> None:
    inbound: ModelEventEnvelope[object] = ModelEventEnvelope(
        payload={}, correlation_id=uuid4()
    )

    out = wrap_outbound_envelope(
        ModelPonged(),
        inbound_envelope=inbound,
        idx=0,
        topic=OUT_TOPIC,
        producer="node_fixture_ping",
    )

    assert out.producer == "node_fixture_ping"


@pytest.mark.unit
def test_wrap_outbound_envelope_without_a_producer_records_none() -> None:
    inbound: ModelEventEnvelope[object] = ModelEventEnvelope(
        payload={}, correlation_id=uuid4()
    )

    out = wrap_outbound_envelope(
        ModelPonged(), inbound_envelope=inbound, idx=0, topic=OUT_TOPIC
    )

    assert out.producer is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_event_emitted_by_a_dispatched_node_carries_its_identity() -> None:
    broker = InMemoryBroker()
    producer = InMemoryTransport(broker=broker, group="producer")
    command: ModelEventEnvelope[BaseModel] = ModelEventEnvelope(
        payload=ModelPing(value=3), correlation_id=uuid4()
    )
    await producer.send(
        IN_TOPIC,
        key=None,
        value=command.model_dump_json().encode("utf-8"),
        headers={},
    )
    route = DispatchRoute(
        name="node_fixture_ping",
        handler=cast(ProtocolLocalRuntimeCallableTarget, _FixtureNodeHandler()),
        published_events={"Ponged": OUT_TOPIC},
        input_model_cls=ModelPing,
    )
    dispatch = RuntimeDispatch(
        consumer=InMemoryTransport(broker=broker, group="node", topics=[IN_TOPIC]),
        producer=producer,
        routing_map={IN_TOPIC: route},
    )
    assert await dispatch.drain() == 1

    reader = InMemoryTransport(broker=broker, group="downstream", topics=[OUT_TOPIC])
    await reader.start()
    messages = await reader.poll(max_messages=10, timeout_ms=0)

    assert [json.loads(m.value)["producer"] for m in messages] == ["node_fixture_ping"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_local_adapter_fanout_carries_the_node_identity() -> None:
    bus = _RecordingBus()
    adapter = LocalRuntimeBusAdapter(
        handler=cast(ProtocolLocalRuntimeCallableTarget, _FixtureNodeHandler()),
        handler_name="_FixtureNodeHandler",
        input_model_cls=ModelLocalPing,
        output_topic=None,
        bus=cast(ProtocolLocalRuntimeBus, bus),
        published_events={"Ponged": OUT_TOPIC},
        producer_node="node_fixture_ping",
    )

    message = _Msg(json.dumps({"value": 1, "correlation_id": str(uuid4())}).encode())
    await adapter.on_message(cast(ProtocolLocalRuntimeMessage, message))

    assert [json.loads(v)["producer"] for v in bus.published] == ["node_fixture_ping"]
