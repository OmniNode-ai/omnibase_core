# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-27474 AC39: the inference response carries why the provider stopped.

The cloud model-call step (omnimarket HandlerInferenceIntent) reads the provider's finish_reason to refuse a
truncated answer, but ModelInferenceResponseData forbids extra keys and has no field for it, so the reason is dropped
at the wire and every cloud run records "absent" (cloud dev 2026-12-22T15:41Z, run c9feea41: finish_reason absent on
the decisions read, while a local run reads "stop").

Failure modes pinned here:
  F1 a response naming its finish reason is refused (extra="forbid") -- the merge-base failure.
  F2 a response that names none (an older producer, or a provider that said nothing) dumps a new key, changing its
     bytes, or reads as a stated reason.
  F3 a blank or unbounded reason is accepted.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from omnibase_core.models.delegation.wire.model_orchestrator_intents import (
    ModelInferenceResponseData,
)


def _response(**kwargs: object) -> ModelInferenceResponseData:
    defaults: dict[str, object] = {
        "correlation_id": uuid4(),
        "content": "ok",
        "model_used": "example-vendor/example-model",
        "llm_call_id": "gen-omn27474",
        "latency_ms": 6479,
        "prompt_tokens": 306,
        "completion_tokens": 209,
        "total_tokens": 515,
    }
    defaults.update(kwargs)
    return ModelInferenceResponseData.model_validate(defaults)


@pytest.mark.unit
@pytest.mark.parametrize(
    "reason", ["stop", "length", "content_filter", "tool_calls", "unrecognised"]
)
def test_a_stated_finish_reason_round_trips(reason: str) -> None:
    """F1."""
    response = _response(finish_reason=reason)
    assert response.finish_reason == reason
    dumped = response.model_dump(mode="json")
    assert dumped["finish_reason"] == reason
    assert (
        ModelInferenceResponseData.model_validate_json(
            response.model_dump_json()
        ).finish_reason
        == reason
    )


@pytest.mark.unit
def test_no_finish_reason_dumps_no_key_and_keeps_an_older_producers_bytes() -> None:
    """F2."""
    response = _response()
    assert response.finish_reason is None
    assert "finish_reason" not in response.model_dump(mode="json")
    older = _response(correlation_id=response.correlation_id)
    assert response.model_dump_json() == older.model_dump_json()
    # Control: the same response with a reason does dump the key.
    assert "finish_reason" in _response(finish_reason="stop").model_dump(mode="json")


@pytest.mark.unit
@pytest.mark.parametrize("bad", ["", "   ", "x" * 65])
def test_a_blank_or_unbounded_reason_is_refused(bad: str) -> None:
    """F3."""
    with pytest.raises(ValidationError):
        _response(finish_reason=bad)
