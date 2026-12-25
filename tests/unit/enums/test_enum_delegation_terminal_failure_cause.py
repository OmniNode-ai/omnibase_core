# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Tests for EnumDelegationTerminalFailureCause.

Part of OMN-16998: a terminal delegation failure must name the provider status
class it actually observed. Before this ticket the enum carried a single member,
so a live HTTP 401 had no cause it could resolve to and was recorded as
``provider_quota_exhausted`` -- corrupting the over-quota refusal metric, which
is measured from this field.

These tests pin the wire vocabulary. The status-to-cause mapping itself is
asserted in omnimarket, where the classifier lives.
"""

import json
from enum import Enum

import pytest

from omnibase_core.enums.enum_delegation_terminal_failure_cause import (
    EnumDelegationTerminalFailureCause,
)

# OMN-19004: the wire value for a run the QUALITY GATE decided, spelled as a
# literal rather than reached for through the enum. Reaching for a member that
# does not exist yet raises AttributeError while this module is being imported,
# which proves the member absent rather than the defect present, and takes the
# whole file down with it. Spelled here, the test below runs against the
# unwidened vocabulary and fails on what that vocabulary cannot say.
GATE_DECIDED_WIRE_VALUE = "quality_gate_refused"

# OMN-19435: the wire values for a run that ran out of its execution budget or
# produced no terminal at all, spelled as literals for the same reason
# GATE_DECIDED_WIRE_VALUE is: reaching for a member that does not exist yet
# raises AttributeError while this module is being imported, which proves the
# member absent rather than the defect present.
TIMEOUT_WIRE_VALUE = "timeout"
NO_TERMINAL_WIRE_VALUE = "no_terminal"

# OMN-20117: the wire value for a run whose runtime shut down under it, spelled
# as a literal for the same reason as the values above.
RUNTIME_SHUTDOWN_WIRE_VALUE = "runtime_shutdown"

# OMN-19448: the wire value for a request refused before any dispatch, spelled
# as a literal for the same reason as the values above.
REFUSED_BEFORE_DISPATCH_WIRE_VALUE = "refused_before_dispatch"

# OMN-21210: the wire value for a run whose every chosen model failed and was
# handed back to the calling session, spelled as a literal for the same reason
# as the values above.
RETURNED_TO_CALLER_WIRE_VALUE = "returned_to_caller"

# OMN-21370: the wire value for a run that ended because the settings store did
# not answer, spelled as a literal for the same reason as the values above.
SETTINGS_STORE_UNAVAILABLE_WIRE_VALUE = "settings_store_unavailable"

# Every member and the exact wire string it serialises to. Adding a member here
# is deliberate: this constant is what makes a silent vocabulary change fail.
EXPECTED_MEMBERS: dict[EnumDelegationTerminalFailureCause, str] = {
    EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED: "provider_quota_exhausted",
    EnumDelegationTerminalFailureCause.AUTH_FAILED: "auth_failed",
    EnumDelegationTerminalFailureCause.PROVIDER_ERROR: "provider_error",
    EnumDelegationTerminalFailureCause.QUALITY_GATE_REFUSED: "quality_gate_refused",
    EnumDelegationTerminalFailureCause.TIMEOUT: TIMEOUT_WIRE_VALUE,
    EnumDelegationTerminalFailureCause.NO_TERMINAL: NO_TERMINAL_WIRE_VALUE,
}

# Every wire value the vocabulary carries. RUNTIME_SHUTDOWN_WIRE_VALUE is added
# as a literal rather than as a member key above, so its absence fails the
# vocabulary test instead of the module import.
EXPECTED_WIRE_VALUES: set[str] = {
    *EXPECTED_MEMBERS.values(),
    RUNTIME_SHUTDOWN_WIRE_VALUE,
    REFUSED_BEFORE_DISPATCH_WIRE_VALUE,
    RETURNED_TO_CALLER_WIRE_VALUE,
    SETTINGS_STORE_UNAVAILABLE_WIRE_VALUE,
}


@pytest.mark.unit
class TestEnumDelegationTerminalFailureCause:
    """Wire-contract tests for the terminal failure cause vocabulary."""

    @pytest.mark.parametrize(("member", "wire_value"), list(EXPECTED_MEMBERS.items()))
    def test_member_serialises_to_its_pinned_wire_value(
        self,
        member: EnumDelegationTerminalFailureCause,
        wire_value: str,
    ) -> None:
        """Each member's wire string is pinned to an exact value.

        These strings cross a process boundary into the terminal payload, so a
        rename is a breaking contract change and must fail here first.
        """
        assert member.value == wire_value
        assert json.dumps(member) == f'"{wire_value}"'

    @pytest.mark.parametrize(("member", "wire_value"), list(EXPECTED_MEMBERS.items()))
    def test_member_round_trips_from_its_wire_value(
        self,
        member: EnumDelegationTerminalFailureCause,
        wire_value: str,
    ) -> None:
        """A wire string deserialises back to the member that produced it."""
        assert EnumDelegationTerminalFailureCause(wire_value) is member

    def test_vocabulary_is_exactly_the_pinned_set(self) -> None:
        """No member exists that this suite does not know about.

        Guards the direction the parametrized tests cannot: they prove every
        expected member is present, this proves no unexpected one is.
        """
        assert {
            member.value for member in EnumDelegationTerminalFailureCause
        } == EXPECTED_WIRE_VALUES

    def test_causes_are_mutually_distinct(self) -> None:
        """Auth, quota and generic provider failures are three separate facts.

        The OMN-16998 defect was an auth failure wearing the quota label. If any
        two of these ever compare equal, that defect becomes unobservable.
        """
        values = [member.value for member in EnumDelegationTerminalFailureCause]
        assert len(values) == len(set(values))

    def test_a_gate_decided_exhaustion_has_a_member_to_land_on(self) -> None:
        """OMN-19004: the ladder can exhaust because the GATE refused every rung.

        Every pre-existing member names a provider-side cause, so that outcome
        had nowhere truthful to go and was recorded against the least-wrong
        provider member. Measured on correlation
        ``73aba966-970c-4f29-987e-d85246152b2d``: five rungs, every one of them
        answered, every one refused by the quality gate, terminal cause
        ``provider_error``. A reader triaging that goes to the provider, the
        credential or the endpoint and finds nothing wrong, because nothing was
        wrong there.

        ``None`` is not the answer either. It means no classification was
        attempted, which is a different fact from a classification that
        succeeded and named the gate.
        """
        assert GATE_DECIDED_WIRE_VALUE in {
            member.value for member in EnumDelegationTerminalFailureCause
        }

    def test_the_gate_decided_cause_is_not_a_provider_cause(self) -> None:
        """The new member must be distinguishable from the provider vocabulary.

        The over-quota refusal metric is measured from this field (OMN-16998).
        A gate refusal folded into any provider member would enter that metric
        as capacity pressure that never happened, which is the same class of
        defect this member exists to remove.
        """
        gate_decided = EnumDelegationTerminalFailureCause(GATE_DECIDED_WIRE_VALUE)
        provider_causes = {
            EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED,
            EnumDelegationTerminalFailureCause.AUTH_FAILED,
            EnumDelegationTerminalFailureCause.PROVIDER_ERROR,
        }

        assert gate_decided not in provider_causes
        assert not gate_decided.value.startswith("provider_")

    def test_a_budget_exhausted_run_has_a_member_to_land_on(self) -> None:
        """OMN-19435: the 240-second handler cancel emits ``status=timeout``.

        Measured on 10 receipts in 7 days of local runs: the handler cancel
        path recorded a null cause, because no member named the run's own
        clock running out rather than any provider or gate response. Emitted
        by the handler cancellation path, never by a provider or the reaper.
        """
        assert TIMEOUT_WIRE_VALUE in {
            member.value for member in EnumDelegationTerminalFailureCause
        }

    def test_a_terminal_less_run_has_a_member_to_land_on(self) -> None:
        """OMN-19435: a run can end with no terminal event ever published.

        Reserved for the reaper: a run for which no component -- provider,
        gate or handler cancellation -- ever emitted a terminal at all, so
        this cause is synthesized by the reaper reconciling against a missing
        record, not reported by the run itself.
        """
        assert NO_TERMINAL_WIRE_VALUE in {
            member.value for member in EnumDelegationTerminalFailureCause
        }

    def test_the_new_members_are_not_provider_causes(self) -> None:
        """Neither new member may enter the over-quota refusal metric.

        The over-quota refusal metric is measured from this field (OMN-16998).
        A timeout or a missing terminal folded into any provider member would
        enter that metric as capacity pressure that never happened -- the
        same class of defect ``QUALITY_GATE_REFUSED`` exists to remove.
        """
        provider_causes = {
            EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED,
            EnumDelegationTerminalFailureCause.AUTH_FAILED,
            EnumDelegationTerminalFailureCause.PROVIDER_ERROR,
        }
        timeout = EnumDelegationTerminalFailureCause(TIMEOUT_WIRE_VALUE)
        no_terminal = EnumDelegationTerminalFailureCause(NO_TERMINAL_WIRE_VALUE)

        assert timeout not in provider_causes
        assert no_terminal not in provider_causes
        assert not timeout.value.startswith("provider_")
        assert not no_terminal.value.startswith("provider_")

    def test_a_run_cut_off_by_its_runtime_shutting_down_has_a_member(self) -> None:
        """OMN-20117: a redeploy can land while a delegation is in flight.

        Measured on the .201 dev lane on 2026-09-29: a collaborator's delegate
        request arrived one second before the deploy agent recreated every
        runtime container, and the caller waited out its 300 s window with no
        terminal at all. The handler that was cut off can now answer its
        cancellation, and it needs a cause that names what decided the run: the
        runtime stopping under it. Not ``TIMEOUT`` (the run's own budget did not
        run out), not ``NO_TERMINAL`` (the run does report itself), and not a
        provider cause (no provider was at fault).
        """
        shutdown = EnumDelegationTerminalFailureCause(RUNTIME_SHUTDOWN_WIRE_VALUE)
        provider_causes = {
            EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED,
            EnumDelegationTerminalFailureCause.AUTH_FAILED,
            EnumDelegationTerminalFailureCause.PROVIDER_ERROR,
        }
        assert shutdown not in provider_causes
        assert shutdown is not EnumDelegationTerminalFailureCause.TIMEOUT
        assert shutdown is not EnumDelegationTerminalFailureCause.NO_TERMINAL

    def test_a_request_refused_before_dispatch_has_a_member(self) -> None:
        """OMN-19448: a refusal before any dispatch must land on a typed cause.

        Measured on the .201 dev lane: correlation
        ``252a8269-bcbc-44f1-a47e-c1fbfa036649`` (written 2026-10-15T00:48:35Z)
        asked for 300 seconds against a task-class ceiling of 240 and was
        refused before dispatch. Its ``delegation_events`` row carried a failed
        outcome with a null cause, an empty attempt history and an empty
        outcome and verdict, and was the one row that failed the acceptance
        falsifier "no failed row has a null cause". Credential-absent refusals
        (2026-10-14T02:25:49Z) have the same shape. No ladder rung ran, so no
        provider, gate, clock or runtime member names what decided the run.
        """
        refused = EnumDelegationTerminalFailureCause(REFUSED_BEFORE_DISPATCH_WIRE_VALUE)
        provider_causes = {
            EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED,
            EnumDelegationTerminalFailureCause.AUTH_FAILED,
            EnumDelegationTerminalFailureCause.PROVIDER_ERROR,
        }
        assert refused not in provider_causes
        assert not refused.value.startswith("provider_")
        assert refused is not EnumDelegationTerminalFailureCause.TIMEOUT
        assert refused is not EnumDelegationTerminalFailureCause.NO_TERMINAL

    def test_a_run_handed_back_to_its_caller_has_a_member(self) -> None:
        """OMN-21210: an exhausted ladder hands the task back to the session.

        Decision D3 of the delegation requirements specification: when every
        model the developer chose fails, the run ends ``returned_to_caller``
        with zero savings and the calling session does the task. Measured on
        receipt ``3861ec7f`` from an onboarding walk on 2026-10-20: every
        attempt failed and the run ended ``quality_gate_refused`` with the last
        provider's error, so the caller was never told the task was theirs.
        Not a provider cause (no single provider decided it) and not
        ``QUALITY_GATE_REFUSED`` (the outcome is the hand-back, whatever each
        attempt's own cause was).
        """
        returned = EnumDelegationTerminalFailureCause(RETURNED_TO_CALLER_WIRE_VALUE)
        provider_causes = {
            EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED,
            EnumDelegationTerminalFailureCause.AUTH_FAILED,
            EnumDelegationTerminalFailureCause.PROVIDER_ERROR,
        }
        assert returned not in provider_causes
        assert not returned.value.startswith("provider_")
        assert returned is not EnumDelegationTerminalFailureCause.QUALITY_GATE_REFUSED

    def test_a_run_whose_settings_store_did_not_answer_has_a_member(self) -> None:
        """OMN-21370: an unanswered settings store is not a provider failure.

        The run ends before any backend is routed, so no provider was asked
        anything. Without a member of its own the error text is unrecognised
        and the run is recorded as ``provider_error``.
        """
        unanswered = EnumDelegationTerminalFailureCause(
            SETTINGS_STORE_UNAVAILABLE_WIRE_VALUE
        )
        provider_causes = {
            EnumDelegationTerminalFailureCause.PROVIDER_QUOTA_EXHAUSTED,
            EnumDelegationTerminalFailureCause.AUTH_FAILED,
            EnumDelegationTerminalFailureCause.PROVIDER_ERROR,
        }
        assert unanswered not in provider_causes
        assert not unanswered.value.startswith("provider_")
        assert (
            unanswered is not EnumDelegationTerminalFailureCause.REFUSED_BEFORE_DISPATCH
        )

    def test_enum_is_a_string_enum(self) -> None:
        """Members must be ``str`` so they serialise without a custom encoder."""
        assert issubclass(EnumDelegationTerminalFailureCause, str)
        assert issubclass(EnumDelegationTerminalFailureCause, Enum)

    def test_unrecognised_wire_value_is_rejected(self) -> None:
        """An unknown cause fails loudly rather than coercing to a member.

        A terminal carrying a cause this build cannot express must surface as an
        error, not silently degrade to the nearest label -- which is the failure
        shape this ticket exists to remove.
        """
        with pytest.raises(ValueError):
            EnumDelegationTerminalFailureCause("rate_limited")
