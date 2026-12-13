# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""How ``onex run-node`` reads a terminal topic's metadata, and why a read failed (OMN-24027).

Before, a missing entry, an error entry and an authorization failure all ended in
"Kafka topic metadata unavailable for <topic>". A retriable reading (a missing entry, leader
election, a timeout) is read again within the budget; any other error is refused at once with
the KafkaError name and code.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError

_RETRIABLE_ERROR_NAMES = frozenset(
    {
        "LEADER_NOT_AVAILABLE",
        "UNKNOWN_TOPIC_OR_PART",
        "REQUEST_TIMED_OUT",
        "BROKER_NOT_AVAILABLE",
        "_TIMED_OUT",
    }
)


def _entry_error(entry: object) -> object | None:
    return getattr(entry, "error", None)


def _retriable(entry: object | None) -> bool:
    if entry is None:
        return True
    name = getattr(_entry_error(entry), "name", None)
    return callable(name) and name() in _RETRIABLE_ERROR_NAMES


def _refusal(topic: str, entry: object | None, attempts: int) -> str:
    if entry is None:
        return (
            f"Kafka topic metadata unavailable for {topic}: the broker's metadata "
            f"response has no entry for it after {attempts} read(s) (topic absent, "
            "or the principal lacks DESCRIBE on it)"
        )
    error = _entry_error(entry)
    name_of = getattr(error, "name", None)
    code_of = getattr(error, "code", None)
    name = name_of() if callable(name_of) else str(error)
    code = code_of() if callable(code_of) else "?"
    return (
        f"Kafka topic metadata unavailable for {topic}: {name} (code {code}) "
        f"after {attempts} read(s)"
    )


class ModelTopicMetadataReadPolicy(BaseModel):
    """The declared retry budget of one terminal-topic metadata read."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    attempts: int = Field(
        default=3, ge=1, description="Reads in all, the first one included."
    )
    delay_seconds: float = Field(
        default=1.0, ge=0.0, description="Wait between two reads."
    )
    timeout_seconds: float = Field(
        default=10.0, gt=0.0, description="Timeout of each read after the first."
    )

    def partition_ids(
        self,
        topic: str,
        first_reading: object | None,
        read_again: Callable[[float], dict[str, object]],
    ) -> list[int]:
        """Return the topic's partition ids, reading again while the reading is retriable.

        Args:
            topic: The topic whose entry is wanted.
            first_reading: The entry the first metadata read returned for the topic, or None.
            read_again: Reads the broker's topic map once more within the given timeout.

        Raises:
            ModelOnexError: The reading is not retriable, or the budget is spent.
        """
        entry = first_reading
        reads = 1
        while reads < self.attempts and _retriable(entry):
            time.sleep(self.delay_seconds)
            try:
                entry = read_again(self.timeout_seconds).get(topic)
            except Exception as exc:
                raise ModelOnexError(
                    error_code=EnumCoreErrorCode.RUNTIME_ERROR,
                    message=f"Kafka topic metadata read {reads + 1} for {topic} failed: {exc}",
                ) from exc
            reads += 1
        if entry is None or _entry_error(entry) is not None:
            raise ModelOnexError(
                error_code=EnumCoreErrorCode.RUNTIME_ERROR,
                message=_refusal(topic, entry, reads),
            )
        return sorted(getattr(entry, "partitions", {}))
