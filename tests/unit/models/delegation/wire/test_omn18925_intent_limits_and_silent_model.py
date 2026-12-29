# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-18925: the inference wire names no output limit or call time of its own.

``ModelInferenceIntent`` required an integer output limit, so a producer could
not say "no limit, use the route's", and refused a call time above 600 seconds,
whatever the model and its output limit called for. The response had no field
for a server that sent nothing in parts, so a run that succeeded could not name
such a model.

Failure modes pinned here:
  F1 an intent that names no output limit is refused, or gets one it never named,
     or puts a null on the wire.
  F2 a stated output limit is dropped or changed.
  F3 a call time above 600 seconds is refused.
  F4 the call time stops being a finite number of at least one second.
  F5 the response cannot say that its server sent nothing in parts.
  F6 an older producer's response reads as a claim, or its bytes change.
"""

from __future__ import annotations

import math
from uuid import uuid4

import pytest
from pydantic import ValidationError

from omnibase_core.models.delegation.wire import (
    ModelInferenceIntent,
    ModelInferenceResponseData,
)

pytestmark = pytest.mark.unit


def _intent(**overrides: object) -> ModelInferenceIntent:
    base: dict[str, object] = {
        "base_url": "https://provider.example/v1/chat/completions",
        "model": "example/model",
        "system_prompt": "s",
        "prompt": "p",
        "correlation_id": uuid4(),
    }
    base.update(overrides)
    return ModelInferenceIntent.model_validate(base)


def _response(**overrides: object) -> ModelInferenceResponseData:
    base: dict[str, object] = {
        "correlation_id": uuid4(),
        "content": "ok",
        "model_used": "example/model",
    }
    base.update(overrides)
    return ModelInferenceResponseData.model_validate(base)


def test_an_unnamed_output_limit_is_none_and_not_on_the_wire() -> None:
    """F1."""
    intent = _intent()

    assert intent.max_tokens is None
    assert "max_tokens" not in intent.model_dump(mode="json")
    back = ModelInferenceIntent.model_validate_json(intent.model_dump_json())
    assert back.max_tokens is None


def test_an_explicit_null_output_limit_reads_as_unnamed() -> None:
    """F1."""
    assert _intent(max_tokens=None).max_tokens is None


@pytest.mark.parametrize("limit", [1, 2048, 65536, 262144])
def test_a_named_output_limit_round_trips(limit: int) -> None:
    """F2."""
    intent = _intent(max_tokens=limit)

    assert intent.model_dump(mode="json")["max_tokens"] == limit
    back = ModelInferenceIntent.model_validate_json(intent.model_dump_json())
    assert back.max_tokens == limit


@pytest.mark.parametrize("seconds", [600.0, 601.0, 3600.0, 86400.0])
def test_a_call_time_above_600_seconds_is_kept(seconds: float) -> None:
    """F3."""
    intent = _intent(timeout_seconds=seconds)

    back = ModelInferenceIntent.model_validate_json(intent.model_dump_json())
    assert back.timeout_seconds == seconds


@pytest.mark.parametrize("seconds", [0.0, 0.999, -1.0, math.inf, math.nan])
def test_a_call_time_that_is_not_a_finite_second_or_more_is_refused(
    seconds: float,
) -> None:
    """F4."""
    with pytest.raises(ValidationError):
        _intent(timeout_seconds=seconds)


@pytest.mark.parametrize("silent", [True, False])
def test_a_success_says_whether_its_server_sent_anything_in_parts(
    silent: bool,
) -> None:
    """F5: ``model_used`` on the same record names the model."""
    response = _response(streamed_nothing=silent)

    assert response.error_message == ""
    assert response.model_used == "example/model"
    assert response.model_dump(mode="json")["streamed_nothing"] is silent
    back = ModelInferenceResponseData.model_validate_json(response.model_dump_json())
    assert back.streamed_nothing is silent


def test_a_response_that_makes_no_claim_keeps_its_bytes() -> None:
    """F6."""
    response = _response()

    assert response.streamed_nothing is None
    assert "streamed_nothing" not in response.model_dump(mode="json")
