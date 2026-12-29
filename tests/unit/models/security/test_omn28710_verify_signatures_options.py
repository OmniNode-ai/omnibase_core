# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Regressions for options that were accepted and then ignored (OMN-28710)."""

import inspect
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from omnibase_core.enums.enum_node_operation import EnumNodeOperation
from omnibase_core.enums.enum_security_event_status import EnumSecurityEventStatus
from omnibase_core.enums.enum_security_event_type import EnumSecurityEventType
from omnibase_core.models.core.model_onex_event import ModelOnexEvent
from omnibase_core.models.core.model_route_spec import ModelRouteSpec
from omnibase_core.models.security.model_node_signature import ModelNodeSignature
from omnibase_core.models.security.model_secure_event_envelope_class import (
    ModelSecureEventEnvelope,
)
from omnibase_core.models.workflow.execution.model_declarative_workflow_step_context import (
    ModelDeclarativeWorkflowStepContext,
)
from omnibase_core.services.replay.service_replay_safety_enforcer import (
    ServiceReplaySafetyEnforcer,
)
from omnibase_core.validation.validator_receipt_gate import validate_pr_receipts


def _signature(
    envelope: ModelSecureEventEnvelope,
    node_id: UUID,
    operation: EnumNodeOperation,
) -> ModelNodeSignature:
    return ModelNodeSignature(
        node_id=node_id,
        signature="c2ln",
        key_id=uuid4(),
        envelope_state_hash=envelope.content_hash,
        operation=operation,
        hop_index=0,
    )


def _signed_envelope() -> tuple[ModelSecureEventEnvelope, UUID, UUID]:
    source, router = uuid4(), uuid4()
    envelope = ModelSecureEventEnvelope(
        payload=ModelOnexEvent(
            event_type="core.node.start",
            node_id=source,
            timestamp=datetime.now(UTC),
            event_id=uuid4(),
        ),
        route_spec=ModelRouteSpec.create_direct_route(f"node://{uuid4()}"),
        source_node_id=source,
        content_hash="a" * 64,
    )
    envelope._update_content_hash()
    envelope.add_signature(_signature(envelope, source, EnumNodeOperation.SOURCE))
    envelope.add_signature(_signature(envelope, router, EnumNodeOperation.ROUTE))
    assert len(envelope.signature_chain.signatures) == 2
    envelope.security_events.clear()
    return envelope, source, router


def _authentication_events(
    envelope: ModelSecureEventEnvelope,
) -> list[tuple[EnumSecurityEventType, EnumSecurityEventStatus]]:
    return [
        (event.event_type, event.status)
        for event in envelope.security_events
        if event.event_type
        in (
            EnumSecurityEventType.AUTHENTICATION_SUCCESS,
            EnumSecurityEventType.AUTHENTICATION_FAILED,
        )
    ]


_FAILURE = [
    (EnumSecurityEventType.AUTHENTICATION_FAILED, EnumSecurityEventStatus.FAILED)
]
_SUCCESS = [
    (EnumSecurityEventType.AUTHENTICATION_SUCCESS, EnumSecurityEventStatus.SUCCESS)
]


@pytest.mark.unit
def test_verify_signatures_trusted_nodes_refuses_signer_outside_set() -> None:
    envelope, source, _ = _signed_envelope()

    result = envelope.verify_signatures(trusted_nodes={str(source)})

    assert result.verified is False
    assert result.status == "untrusted_signer"
    assert _authentication_events(envelope) == _FAILURE


@pytest.mark.unit
def test_verify_signatures_trusted_nodes_empty_set_trusts_nobody() -> None:
    envelope, _, _ = _signed_envelope()

    result = envelope.verify_signatures(trusted_nodes=set())

    assert result.verified is False
    assert result.status == "untrusted_signer"


@pytest.mark.unit
@pytest.mark.parametrize("restrict", [True, False])
def test_verify_signatures_trusted_nodes_accepts_trusted_or_unrestricted(
    restrict: bool,
) -> None:
    envelope, source, router = _signed_envelope()
    trusted = {str(source), str(router)} if restrict else None

    result = envelope.verify_signatures(trusted_nodes=trusted)

    assert result.verified is True
    assert result.status == "valid"
    assert _authentication_events(envelope) == _SUCCESS


@pytest.mark.unit
def test_verify_signatures_failure_event_on_broken_chain() -> None:
    envelope, _, _ = _signed_envelope()
    envelope.signature_chain.signatures[1].previous_signature_hash = "0" * 64

    result = envelope.verify_signatures()

    assert result.verified is False
    assert _authentication_events(envelope) == _FAILURE


@pytest.mark.unit
def test_verify_signatures_failure_event_on_tampered_content() -> None:
    envelope, _, _ = _signed_envelope()
    envelope.content_hash = "b" * 64

    result = envelope.verify_signatures()

    assert result.status == "tampered"
    assert _authentication_events(envelope) == _FAILURE


@pytest.mark.unit
def test_verify_signatures_failure_event_without_signatures() -> None:
    envelope, _, _ = _signed_envelope()
    envelope.signature_chain.signatures.clear()

    result = envelope.verify_signatures()

    assert result.status == "no_signatures"
    assert _authentication_events(envelope) == _FAILURE


@pytest.mark.unit
@pytest.mark.parametrize(
    ("accepting_callable", "removed_name"),
    [
        (validate_pr_receipts, "pr_author"),
        (ServiceReplaySafetyEnforcer.__init__, "effect_recorder"),
        (ModelDeclarativeWorkflowStepContext.__init__, "workflow_context"),
    ],
)
def test_unread_option_is_not_accepted(
    accepting_callable: object, removed_name: str
) -> None:
    assert callable(accepting_callable)
    assert removed_name not in inspect.signature(accepting_callable).parameters
