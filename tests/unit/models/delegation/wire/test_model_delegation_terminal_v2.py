# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Contract tests for the concrete delegation terminal v2 wire models."""

from __future__ import annotations

import json
from typing import Any, get_type_hints
from uuid import uuid4

import pytest
from pydantic import ValidationError

from omnibase_core.enums.enum_delegation_output_shape import EnumDelegationOutputShape
from omnibase_core.models.delegation.wire import (
    EnumDelegationRoutingDisposition,
    EnumDelegationTerminalFailureCause,
    EnumDelegationTerminalOutcome,
    EnumDelegationUnroutedReason,
    EnumQualityScoreComparison,
    ModelDelegationContractEvidence,
    ModelDelegationRawResponse,
    ModelDelegationTerminalCompletedV2,
    ModelDelegationTerminalFailedRoutedV2,
    ModelDelegationTerminalFailedUnroutedV2,
    ModelQualityBarEvaluation,
)
from omnibase_core.models.delegation.wire.model_delegation_terminal_v2 import (
    _ModelDelegationTerminalCommonV2,
)


def _common_payload() -> dict[str, Any]:
    return {
        "correlation_id": str(uuid4()),
        "task_type": "code_review",
        "model_used": "qwen3-coder",
        "endpoint_url": "https://diagnostic.example/v1",
        "content": "review complete",
        "latency_ms": 42,
        "prompt_tokens": 10,
        "completion_tokens": 20,
        "total_tokens": 30,
        "fallback_to_claude": False,
        "failure_reason": "",
        "tokens_to_compliance": 30,
        "compliance_attempts": 1,
        "escalation_count": 0,
        "escalation_history": [],
        "routing_tiers_hash": "sha256:routing",
        "escalation_config_hash": "sha256:escalation",
        "attempts_count": 1,
        "cumulative_attempt_cost": 0.01,
        "cumulative_input_tokens": 10,
        "cumulative_output_tokens": 20,
        "final_attempt_cost": 0.01,
        "context_pack_hash": "",
        "cost_tier_name": "local",
        "tenant_id": "tenant-a",
    }


def _quality_bar_evaluation() -> dict[str, Any]:
    return {
        "quality_score": 0.95,
        "required_quality_bar": 0.9,
        "score_vs_required_bar": EnumQualityScoreComparison.AT_OR_ABOVE_BAR.value,
    }


def _below_quality_bar_evaluation() -> dict[str, Any]:
    return {
        "quality_score": 0.89,
        "required_quality_bar": 0.9,
        "score_vs_required_bar": EnumQualityScoreComparison.BELOW_BAR.value,
    }


def _completed_payload() -> dict[str, Any]:
    return {
        **_common_payload(),
        "routing_disposition": EnumDelegationRoutingDisposition.ROUTED.value,
        "terminal_outcome": EnumDelegationTerminalOutcome.COMPLETED.value,
        "backend_ref": "local-coder",
        "pricing_manifest_version": 7,
        "quality_passed": True,
        "quality_bar_evaluation": _quality_bar_evaluation(),
        "failed_acceptance_criteria": (),
    }


def _routed_failure_payload() -> dict[str, Any]:
    return {
        **_common_payload(),
        "routing_disposition": EnumDelegationRoutingDisposition.ROUTED.value,
        "terminal_outcome": EnumDelegationTerminalOutcome.FAILED.value,
        "backend_ref": "local-coder",
        "pricing_manifest_version": 7,
        "quality_passed": False,
        "quality_bar_evaluation": _quality_bar_evaluation(),
        "failed_acceptance_criteria": ("response_non_empty",),
        "terminal_failure_reason": "provider refused the request",
        "routed_failure_cause": {
            "kind": "provider",
            "cause": "provider_error",
        },
    }


def _unrouted_payload() -> dict[str, Any]:
    return {
        **_common_payload(),
        "routing_disposition": EnumDelegationRoutingDisposition.UNROUTED.value,
        "terminal_outcome": EnumDelegationTerminalOutcome.FAILED.value,
        "unrouted_reason": EnumDelegationUnroutedReason.NO_ELIGIBLE_BACKEND.value,
        "terminal_failure_reason": "no backend matched the route",
    }


@pytest.mark.unit
def test_completed_terminal_round_trips() -> None:
    terminal = ModelDelegationTerminalCompletedV2.model_validate(_completed_payload())

    restored = ModelDelegationTerminalCompletedV2.model_validate_json(
        terminal.model_dump_json()
    )

    assert restored == terminal
    assert restored.routing_disposition is EnumDelegationRoutingDisposition.ROUTED
    assert restored.terminal_outcome is EnumDelegationTerminalOutcome.COMPLETED


@pytest.mark.unit
def test_unrouted_terminal_round_trips() -> None:
    terminal = ModelDelegationTerminalFailedUnroutedV2.model_validate(
        _unrouted_payload()
    )

    restored = ModelDelegationTerminalFailedUnroutedV2.model_validate_json(
        terminal.model_dump_json()
    )

    assert restored == terminal
    assert restored.routing_disposition is EnumDelegationRoutingDisposition.UNROUTED
    assert restored.terminal_outcome is EnumDelegationTerminalOutcome.FAILED


@pytest.mark.unit
def test_only_routed_response_contract_evidence_is_optional() -> None:
    for model, optional in (
        (ModelDelegationTerminalCompletedV2, {"response_contract_evidence"}),
        (ModelDelegationTerminalFailedRoutedV2, {"response_contract_evidence"}),
        (ModelDelegationTerminalFailedUnroutedV2, set()),
    ):
        assert {
            name
            for name, field in model.model_fields.items()
            if not field.is_required()
        } == optional


@pytest.mark.unit
@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (ModelDelegationTerminalCompletedV2, _completed_payload()),
        (ModelDelegationTerminalFailedRoutedV2, _routed_failure_payload()),
    ],
)
def test_raw_response_names_its_origin_inside_both_routed_terminals(
    model: type[
        ModelDelegationTerminalCompletedV2 | ModelDelegationTerminalFailedRoutedV2
    ],
    payload: dict[str, Any],
) -> None:
    legacy = json.dumps(payload, separators=(",", ":"))
    terminal = model.model_validate_json(legacy)
    assert terminal.model_dump_json() == legacy
    assert "response_contract_evidence" not in terminal.model_dump()

    evidence = ModelDelegationContractEvidence(
        conveyed=True,
        validated=payload["quality_passed"],
        output_shape=EnumDelegationOutputShape.PLAIN_TEXT,
        contract_sha256="a" * 64,
        channel="messages[0].content",
        raw_response=ModelDelegationRawResponse.model_validate(
            {
                **ModelDelegationRawResponse.from_provider_content(
                    "raw answer\n", source_field="choices[0].message.content"
                ).model_dump(),
                "provider_response_id": "resp-7",
                "provider_reported_model": "provider/model-v2",
            }
        ),
    )
    observed = model.model_validate({**payload, "response_contract_evidence": evidence})
    restored = model.model_validate_json(observed.model_dump_json())
    assert restored.response_contract_evidence == evidence
    assert restored.model_dump(mode="json")["response_contract_evidence"] == (
        evidence.model_dump(mode="json")
    )
    cleared = model.model_validate({**payload, "response_contract_evidence": None})
    assert cleared.model_dump_json() == legacy

    unnamed = ModelDelegationContractEvidence.model_validate(
        {
            **evidence.model_dump(),
            "raw_response": ModelDelegationRawResponse.from_provider_content(
                "raw answer\n", source_field="choices[0].message.content"
            ),
        }
    )
    written = model.model_validate(
        {**payload, "response_contract_evidence": unnamed}
    ).model_dump_json()
    assert "provider_re" not in written
    assert model.model_validate_json(written).model_dump_json() == written


@pytest.mark.unit
@pytest.mark.parametrize(
    "block",
    [
        None,
        {
            "conveyed": True,
            "validated": False,
            "output_shape": "plain_text",
            "contract_sha256": "a" * 64,
            "channel": "messages[0].content",
        },
    ],
    ids=["null", "populated"],
)
def test_raw_response_names_its_origin_never_on_an_unrouted_failure(
    block: dict[str, Any] | None,
) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ModelDelegationTerminalFailedUnroutedV2.model_validate(
            {**_unrouted_payload(), "response_contract_evidence": block}
        )


@pytest.mark.unit
def test_shared_base_has_no_nullable_field() -> None:
    annotations = get_type_hints(_ModelDelegationTerminalCommonV2)

    assert annotations
    assert all("NoneType" not in str(annotation) for annotation in annotations.values())


@pytest.mark.unit
@pytest.mark.parametrize(
    "backend_ref",
    [
        "https://backend.example/v1",
        "//backend.example",
        "mailto:ops@example.com",
        "backend:local-coder",
        " ",
        " local-coder ",
    ],
)
def test_backend_ref_rejects_url_or_uri_shape(backend_ref: str) -> None:
    payload = _completed_payload()
    payload["backend_ref"] = backend_ref

    with pytest.raises(ValidationError, match=r"not a URL or URI|nonblank"):
        ModelDelegationTerminalCompletedV2.model_validate(payload)


@pytest.mark.unit
def test_unrouted_terminal_rejects_routed_or_quality_fields() -> None:
    payload = _unrouted_payload()
    payload["backend_ref"] = "local-coder"
    payload["quality_passed"] = False

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ModelDelegationTerminalFailedUnroutedV2.model_validate(payload)


@pytest.mark.unit
def test_unrouted_terminal_rejects_quality_field_without_routed_field() -> None:
    payload = _unrouted_payload()
    payload["quality_bar_evaluation"] = _below_quality_bar_evaluation()

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ModelDelegationTerminalFailedUnroutedV2.model_validate(payload)


@pytest.mark.unit
def test_routed_failure_requires_exactly_one_closed_failure_cause() -> None:
    payload = _routed_failure_payload()
    del payload["routed_failure_cause"]

    with pytest.raises(ValidationError, match="routed_failure_cause"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
def test_routed_failure_requires_its_top_level_quality_bar_evaluation() -> None:
    payload = _routed_failure_payload()
    del payload["quality_bar_evaluation"]

    with pytest.raises(ValidationError, match="quality_bar_evaluation"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
def test_provider_failure_carries_one_quality_bar_evaluation() -> None:
    terminal = ModelDelegationTerminalFailedRoutedV2.model_validate(
        _routed_failure_payload()
    )

    assert terminal.quality_bar_evaluation.required_quality_bar == 0.9
    assert terminal.routed_failure_cause.kind == "provider"


@pytest.mark.unit
def test_provider_failure_requires_a_closed_enum_cause() -> None:
    payload = _routed_failure_payload()
    del payload["routed_failure_cause"]["cause"]

    with pytest.raises(ValidationError, match="cause"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
def test_provider_branch_refuses_a_gate_decided_cause() -> None:
    """OMN-19004: widening the cause vocabulary must not widen the provider branch.

    This union already separates the two subsystems structurally: a provider
    fault is ``kind="provider"`` carrying a typed cause, and a gate refusal is
    ``kind="quality_gate_rejection"`` carrying none. Adding a gate-decided
    member to the cause enum makes a third, contradictory spelling reachable --
    a provider-kind failure whose cause says the gate decided it. That is the
    same defect the member was added to remove, one level down, so the branch
    refuses it at construction rather than leaving the union to be read two
    ways.
    """
    payload = _routed_failure_payload()
    payload["routed_failure_cause"]["cause"] = "quality_gate_refused"

    with pytest.raises(ValidationError, match="quality_gate_rejection"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
def test_provider_branch_still_accepts_every_provider_cause() -> None:
    """Positive control: the refusal above is scoped to the one non-provider member."""
    for cause in (
        EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED,
        EnumDelegationTerminalFailureCause.AUTH_FAILED,
        EnumDelegationTerminalFailureCause.PROVIDER_ERROR,
    ):
        payload = _routed_failure_payload()
        payload["routed_failure_cause"]["cause"] = cause.value

        terminal = ModelDelegationTerminalFailedRoutedV2.model_validate(payload)

        assert terminal.routed_failure_cause.kind == "provider"
        assert terminal.routed_failure_cause.cause is cause


def test_routed_failure_rejects_an_unknown_cause_discriminator() -> None:
    payload = _routed_failure_payload()
    payload["routed_failure_cause"] = {"kind": "unknown"}

    with pytest.raises(ValidationError, match="tag"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
def test_quality_gate_rejection_cannot_claim_quality_passed() -> None:
    payload = _routed_failure_payload()
    payload["quality_passed"] = True
    payload["routed_failure_cause"] = {
        "kind": "quality_gate_rejection",
    }
    payload["quality_bar_evaluation"] = _below_quality_bar_evaluation()

    with pytest.raises(ValidationError, match="quality_passed=false"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
def test_quality_gate_rejection_is_a_valid_routed_failure_cause() -> None:
    payload = _routed_failure_payload()
    payload["routed_failure_cause"] = {
        "kind": "quality_gate_rejection",
    }
    payload["quality_bar_evaluation"] = _below_quality_bar_evaluation()

    terminal = ModelDelegationTerminalFailedRoutedV2.model_validate(payload)

    assert terminal.routed_failure_cause.kind == "quality_gate_rejection"
    assert (
        terminal.quality_bar_evaluation.score_vs_required_bar
        is EnumQualityScoreComparison.BELOW_BAR
    )


@pytest.mark.unit
def test_quality_gate_rejection_rejects_non_failing_quality_evidence() -> None:
    payload = _routed_failure_payload()
    payload["routed_failure_cause"] = {"kind": "quality_gate_rejection"}

    with pytest.raises(ValidationError, match="quality_gate_rejection requires"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("cause", "extra_field"),
    [
        (
            {"kind": "provider", "cause": "provider_error"},
            "quality_bar_evaluation",
        ),
        ({"kind": "quality_gate_rejection"}, "quality_bar_evaluation"),
    ],
)
def test_routed_failure_cause_rejects_nested_duplicate_quality_evaluation(
    cause: dict[str, Any], extra_field: str
) -> None:
    payload = _routed_failure_payload()
    cause[extra_field] = _below_quality_bar_evaluation()
    payload["routed_failure_cause"] = cause
    if cause["kind"] == "quality_gate_rejection":
        payload["quality_bar_evaluation"] = _below_quality_bar_evaluation()

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
def test_quality_gate_rejection_rejects_a_provider_cause_field() -> None:
    payload = _routed_failure_payload()
    payload["routed_failure_cause"] = {
        "kind": "quality_gate_rejection",
        "cause": "provider_error",
    }
    payload["quality_bar_evaluation"] = _below_quality_bar_evaluation()

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        _routed_failure_payload(),
        {
            **_routed_failure_payload(),
            "routed_failure_cause": {"kind": "quality_gate_rejection"},
            "quality_bar_evaluation": _below_quality_bar_evaluation(),
        },
    ],
)
def test_routed_failure_round_trip_serializes_quality_evaluation_once(
    payload: dict[str, Any],
) -> None:
    terminal = ModelDelegationTerminalFailedRoutedV2.model_validate(payload)

    serialized = terminal.model_dump(mode="json")
    restored = ModelDelegationTerminalFailedRoutedV2.model_validate_json(
        terminal.model_dump_json()
    )

    assert restored == terminal
    assert serialized["quality_bar_evaluation"] == payload["quality_bar_evaluation"]
    assert "quality_bar_evaluation" not in serialized["routed_failure_cause"]
    assert terminal.model_dump_json().count('"quality_bar_evaluation"') == 1


@pytest.mark.unit
def test_quality_bar_evaluation_rejects_contradictory_comparison() -> None:
    payload = _quality_bar_evaluation()
    payload["score_vs_required_bar"] = EnumQualityScoreComparison.BELOW_BAR.value

    with pytest.raises(ValidationError, match="must match quality_score"):
        ModelQualityBarEvaluation.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("payload_mutation", "match"),
    [
        (
            lambda payload: payload.update(
                quality_bar_evaluation={
                    "quality_score": 0.89,
                    "required_quality_bar": 0.9,
                    "score_vs_required_bar": "below_bar",
                }
            ),
            "cannot be below required_quality_bar",
        ),
        (
            lambda payload: payload.update(
                failed_acceptance_criteria=("response_non_empty",)
            ),
            "cannot carry failed_acceptance_criteria",
        ),
    ],
)
def test_completed_quality_invariants_are_preserved(
    payload_mutation: Any, match: str
) -> None:
    payload = _completed_payload()
    payload_mutation(payload)

    with pytest.raises(ValidationError, match=match):
        ModelDelegationTerminalCompletedV2.model_validate(payload)


@pytest.mark.unit
def test_provider_failure_above_bar_requires_failed_criteria() -> None:
    payload = _routed_failure_payload()
    payload["failed_acceptance_criteria"] = ()

    with pytest.raises(ValidationError, match="must carry failed_acceptance_criteria"):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("payload_mutation", "match"),
    [
        (lambda payload: payload.update(total_tokens=31), "total_tokens must equal"),
        (
            lambda payload: payload.update(failed_acceptance_criteria=(" ",)),
            "must not be blank",
        ),
    ],
)
def test_v1_invariants_are_preserved(payload_mutation: Any, match: str) -> None:
    payload = _routed_failure_payload()
    payload_mutation(payload)

    with pytest.raises(ValidationError, match=match):
        ModelDelegationTerminalFailedRoutedV2.model_validate(payload)
