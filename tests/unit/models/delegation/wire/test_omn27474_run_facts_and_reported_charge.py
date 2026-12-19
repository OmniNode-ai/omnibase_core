# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-27474 r6: the wire carries a cloud run's timings, serving backend, host and requested model, and the charge
the provider reported for one call.

The cloud dashboard's runs table already stores execution_duration_ms, queue_wait_ms, backend_id, host and
requested_model from a canonical terminal (omnimarket node_projection_delegation), but ModelDelegationResult forbids
extra keys, so a cloud producer cannot send them and the columns stay empty. OpenRouter states each call's charge as
usage.cost; ModelInferenceResponseData had no field for it, so the cloud orchestrator re-priced the call from tokens
and a paid run whose model has no declared price read as unknown spend.

Failure modes pinned here:
  F1 a terminal naming the run facts is refused (extra="forbid") -- the merge-base failure.
  F2 an older producer's terminal, which names none of them, stops parsing or dumps new keys (changed bytes).
  F3 a negative duration or wait is accepted.
  F4 a reported charge is refused, rounded through float, or a negative one accepted.
  F5 an unreported charge reads or dumps as 0 instead of absent.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from omnibase_core.models.delegation.wire import ModelDelegationResult
from omnibase_core.models.delegation.wire.model_orchestrator_intents import (
    ModelInferenceResponseData,
)

_RUN_FACTS: dict[str, object] = {
    "execution_duration_ms": 15636,
    "queue_wait_ms": 412,
    "backend_id": "tenant-overlay-openrouter",
    "host": "openrouter.ai",
    "requested_model": "example-vendor/example-model",
}


def _result(**kwargs: object) -> ModelDelegationResult:
    defaults: dict[str, object] = {
        "correlation_id": uuid4(),
        "task_type": "test",
        "model_used": "example-vendor/example-model",
        "endpoint_url": "https://openrouter.ai/api/v1/chat/completions",
        "content": "ok",
        "quality_passed": True,
        "quality_score": 1.0,
        "latency_ms": 12,
        "fallback_to_claude": False,
    }
    defaults.update(kwargs)
    return ModelDelegationResult.model_validate(defaults)


def _response(**kwargs: object) -> ModelInferenceResponseData:
    defaults: dict[str, object] = {
        "correlation_id": uuid4(),
        "content": "ok",
        "model_used": "example-vendor/example-model",
    }
    defaults.update(kwargs)
    return ModelInferenceResponseData.model_validate(defaults)


@pytest.mark.unit
class TestTheTerminalCarriesTheRunFacts:
    def test_a_terminal_naming_the_run_facts_round_trips_on_the_wire(self) -> None:
        """F1."""
        dumped = _result(**_RUN_FACTS).model_dump(mode="json")
        for key, value in _RUN_FACTS.items():
            assert dumped[key] == value
        assert (
            ModelDelegationResult.model_validate(dumped).model_dump(mode="json")
            == dumped
        )

    def test_an_older_terminal_parses_and_dumps_none_of_the_new_keys(self) -> None:
        """F2: unchanged bytes for every producer that does not send them."""
        dumped = _result().model_dump(mode="json")
        assert not set(_RUN_FACTS) & set(dumped)
        parsed = ModelDelegationResult.model_validate(dumped)
        for key in _RUN_FACTS:
            assert getattr(parsed, key) is None

    @pytest.mark.parametrize("key", ["execution_duration_ms", "queue_wait_ms"])
    def test_a_negative_duration_is_refused(self, key: str) -> None:
        """F3."""
        with pytest.raises(ValidationError):
            _result(**{key: -1})

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_backend_is_refused_not_carried(self, blank: str) -> None:
        """F3: a blank name would read as a known backend."""
        with pytest.raises(ValidationError):
            _result(backend_id=blank)

    def test_a_measured_zero_wait_is_kept(self) -> None:
        """F3 control: 0 ms is a measured wait, not an absent one."""
        assert _result(queue_wait_ms=0).model_dump(mode="json")["queue_wait_ms"] == 0


@pytest.mark.unit
class TestTheResponseCarriesTheReportedCharge:
    def test_a_reported_charge_round_trips_exactly(self) -> None:
        """F4: no float rounding on a sub-cent charge."""
        charge = Decimal("0.000123456789")
        dumped = _response(provider_reported_cost_usd=charge).model_dump(mode="json")
        parsed = ModelInferenceResponseData.model_validate(dumped)
        assert parsed.provider_reported_cost_usd == charge

    def test_a_negative_charge_is_refused(self) -> None:
        """F4."""
        with pytest.raises(ValidationError):
            _response(provider_reported_cost_usd=Decimal("-0.01"))

    def test_an_unreported_charge_is_absent_not_zero(self) -> None:
        """F5: unchanged bytes, and nothing a reader could take as a measured $0."""
        response = _response()
        assert response.provider_reported_cost_usd is None
        assert "provider_reported_cost_usd" not in response.model_dump(mode="json")

    def test_a_reported_zero_is_kept_as_zero(self) -> None:
        """F5 control: a provider-stated $0 is a statement, kept; pricing rules decide what it means."""
        assert (
            _response(
                provider_reported_cost_usd=Decimal("0")
            ).provider_reported_cost_usd
            == 0
        )
