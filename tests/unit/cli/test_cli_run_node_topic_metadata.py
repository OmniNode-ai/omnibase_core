# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-24027: ``onex run-node`` names why the terminal topic's metadata read failed.

Before, a None entry, an error entry and an authorization failure all ended in
"Kafka topic metadata unavailable for <topic>". A retriable reading is now read again
(``3`` reads in all) and any other refusal carries the KafkaError
name and code. The refusal still comes before anything is published.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from confluent_kafka import KafkaError

from omnibase_core.cli.cli_run_node import publish_and_poll
from omnibase_core.errors.model_onex_error import ModelOnexError

pytestmark = pytest.mark.unit

_TOPIC = "onex.evt.omnimarket.branch-deploy-completed.v1"


def _entry(code: int | None) -> MagicMock:
    entry = MagicMock()
    entry.partitions = {0: object()}
    entry.error = None if code is None else KafkaError(code)
    return entry


def _metadata(entry: MagicMock | None) -> MagicMock:
    metadata = MagicMock()
    metadata.topics = {} if entry is None else {_TOPIC: entry}
    return metadata


def _run(readings: list[MagicMock | None]) -> tuple[MagicMock, MagicMock, str]:
    consumer = MagicMock()
    consumer.list_topics.side_effect = [_metadata(r) for r in readings]
    consumer.poll.return_value = None
    producer = MagicMock()
    producer.flush.return_value = 0
    message = ""
    with (
        patch("confluent_kafka.Consumer", return_value=consumer),
        patch("confluent_kafka.Producer", return_value=producer),
        patch(
            "omnibase_core.models.event_bus.model_topic_metadata_read_policy.time.sleep"
        ),
    ):
        try:
            publish_and_poll(
                node_id="test-node",
                payload={"foo": "bar"},
                timeout=1,
                bootstrap_servers="localhost:19092",
                command_topic="onex.cmd.test.command.v1",
                response_topic=_TOPIC,
            )
        except ModelOnexError as exc:
            message = str(exc.message)
    return consumer, producer, message


def test_absent_topic_names_absence_after_every_read() -> None:
    consumer, producer, message = _run([None] * 3)
    assert consumer.list_topics.call_count == 3
    assert "no entry" in message
    assert _TOPIC in message
    producer.produce.assert_not_called()


def test_authorization_failure_names_kafka_error_and_is_not_retried() -> None:
    consumer, producer, message = _run([_entry(KafkaError.TOPIC_AUTHORIZATION_FAILED)])
    assert consumer.list_topics.call_count == 1
    assert "TOPIC_AUTHORIZATION_FAILED" in message
    assert str(KafkaError.TOPIC_AUTHORIZATION_FAILED) in message
    producer.produce.assert_not_called()


def test_leader_not_available_is_retried_then_succeeds() -> None:
    consumer, producer, message = _run(
        [_entry(KafkaError.LEADER_NOT_AVAILABLE), _entry(None)]
    )
    assert consumer.list_topics.call_count == 2
    assert message == ""
    producer.produce.assert_called_once()


def test_leader_not_available_every_read_names_the_error() -> None:
    consumer, producer, message = _run([_entry(KafkaError.LEADER_NOT_AVAILABLE)] * 3)
    assert consumer.list_topics.call_count == 3
    assert "LEADER_NOT_AVAILABLE" in message
    producer.produce.assert_not_called()


def test_absent_then_present_is_read_again() -> None:
    consumer, producer, message = _run([None, _entry(None)])
    assert consumer.list_topics.call_count == 2
    assert message == ""
    producer.produce.assert_called_once()
