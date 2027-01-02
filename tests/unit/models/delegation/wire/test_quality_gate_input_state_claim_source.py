# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The quality gate input can name the text that may support a claim of state.

``grounding_source`` supports everything a response says: its names, its numbers
and a claim of state such as "OMN-111 is merged". When a caller sends facts
beside the task, only those facts may support such a claim, while names and
numbers may still come from the task. ``state_claim_source`` carries that
narrower text. Left out, it is not written into the message, so a consumer that
has no such field reads the message as before.
"""

from __future__ import annotations

from uuid import UUID

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from omnibase_core.models.delegation.wire import ModelQualityGateInput
from omnibase_core.models.delegation.wire.model_orchestrator_intents import (
    ModelQualityGateIntent,
)

# The message the model wrote for these values before the field existed.
_DUMP_WITHOUT_THE_FIELD = (
    '{"correlation_id":"00000000-0000-0000-0000-000000000001",'
    '"task_type":"document",'
    '"llm_response_content":"OMN-111 is merged.",'
    '"expected_markers":[],"min_response_length":60,'
    '"dod_deterministic":[],"dod_heuristic":[],'
    '"quality_contract_mode":"extend_task_class",'
    '"acceptance_criteria":[],'
    '"grounding_source":"OMN-111 is not started."}'
)


def _input(**overrides: object) -> ModelQualityGateInput:
    fields: dict[str, object] = {
        "correlation_id": UUID(int=1),
        "task_type": "document",
        "llm_response_content": "OMN-111 is merged.",
        "grounding_source": "OMN-111 is not started.",
    }
    fields.update(overrides)
    return ModelQualityGateInput.model_validate(fields)


def _consumer_without_the_field() -> type[BaseModel]:
    """The input model as a consumer that predates the field declares it."""
    fields = {
        name: (info.annotation, info)
        for name, info in ModelQualityGateInput.model_fields.items()
        if name != "state_claim_source"
    }
    return create_model(
        "QualityGateInputWithoutStateClaimSource",
        __config__=ConfigDict(frozen=True, extra="forbid"),
        **fields,
    )


@pytest.mark.unit
def test_state_claim_source_is_accepted_and_round_trips() -> None:
    gate_input = _input(state_claim_source="OMN-111 is not started.")

    decoded = ModelQualityGateInput.model_validate_json(gate_input.model_dump_json())
    assert decoded.state_claim_source == "OMN-111 is not started."
    assert decoded.grounding_source == gate_input.grounding_source


@pytest.mark.unit
def test_unset_state_claim_source_leaves_the_message_byte_for_byte() -> None:
    gate_input = _input()

    assert gate_input.state_claim_source is None
    assert "state_claim_source" not in gate_input.model_dump()
    assert gate_input.model_dump_json() == _DUMP_WITHOUT_THE_FIELD


@pytest.mark.unit
def test_a_consumer_without_the_field_accepts_an_unset_message() -> None:
    consumer = _consumer_without_the_field()

    consumer.model_validate_json(_input().model_dump_json())


@pytest.mark.unit
def test_a_consumer_without_the_field_refuses_a_message_that_carries_it() -> None:
    consumer = _consumer_without_the_field()
    sent = _input(state_claim_source="OMN-111 is not started.").model_dump_json()

    with pytest.raises(ValidationError, match="state_claim_source"):
        consumer.model_validate_json(sent)


@pytest.mark.unit
def test_the_gate_intent_keeps_the_two_texts_apart() -> None:
    # The intent is what the orchestrator sends to the gate. Two different
    # texts, so that neither can stand in for the other unnoticed.
    set_input = _input(
        grounding_source="Say whether OMN-111 is merged.",
        state_claim_source="OMN-111 is not started.",
    )

    decoded = ModelQualityGateIntent.model_validate_json(
        ModelQualityGateIntent(payload=set_input).model_dump_json()
    ).payload
    unset_message = ModelQualityGateIntent(payload=_input()).model_dump_json()

    assert decoded.grounding_source == "Say whether OMN-111 is merged."
    assert decoded.state_claim_source == "OMN-111 is not started."
    assert unset_message == (
        f'{{"intent":"quality_gate","payload":{_DUMP_WITHOUT_THE_FIELD}}}'
    )


@pytest.mark.unit
def test_an_empty_named_text_is_sent_as_named() -> None:
    # Empty is not left out: it says no text supports a claim of state. Dropped
    # from the message, the claim would be judged on grounding_source.
    intent = ModelQualityGateIntent(payload=_input(state_claim_source=""))

    sent = intent.model_dump_json()

    assert '"state_claim_source":""' in sent
    assert ModelQualityGateIntent.model_validate_json(sent).payload == _input(
        state_claim_source=""
    )
    assert intent.payload.state_claim_source == ""


# Lines, tabs, both line endings, edge whitespace, words outside ASCII in a
# composed and a decomposed form, and markup: what a real fact text holds.
_LONG_TEXT = (
    " \t\n  OMN-111 is Not started.\r\n\r\n\n"
    + 'caf\u00e9 cafe\u0301 \u2192 <b>&amp;</b> \\n "quoted"\tx  y\n' * 4000
    + "OMN-222 is merged.\n \t "
)


@pytest.mark.unit
@pytest.mark.parametrize("named", [_LONG_TEXT, " \n\t ", "null", "0"])
def test_a_named_text_arrives_character_for_character(named: str) -> None:
    # Cut, trimmed or normalised, the text could lose the line that says a
    # ticket is not merged.
    gate_input = _input(state_claim_source=named)
    intent = ModelQualityGateIntent(payload=gate_input)

    from_json = ModelQualityGateIntent.model_validate_json(intent.model_dump_json())
    from_python = ModelQualityGateIntent.model_validate(intent.model_dump())

    assert len(_LONG_TEXT) > 100_000
    assert gate_input.state_claim_source == named
    assert from_json.payload.state_claim_source == named
    assert from_python.payload.state_claim_source == named
    assert from_json == intent
    assert intent.model_dump(mode="json")["payload"]["state_claim_source"] == named


@pytest.mark.unit
def test_state_claim_source_must_be_text() -> None:
    with pytest.raises(ValidationError, match="state_claim_source"):
        _input(state_claim_source=42)
