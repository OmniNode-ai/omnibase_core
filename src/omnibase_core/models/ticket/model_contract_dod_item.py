# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""ModelContractDodItem — DoD evidence item for ticket contract governance.

OMN-10064 / OMN-9582: This model represents a single Definition of Done
evidence item as used in ModelTicketContract.dod_evidence. It is DISTINCT
from ModelDodEvidenceItem in models/contracts/ticket/model_dod_evidence_item.py,
which serves the PR-gate receipt validation path.

After Task 4 lands (OCC re-export + ModelDodCheck collision resolution),
OCC will re-export this class as its ModelDodEvidenceItem.

Field inventory (from OCC model_ticket_contract.py line 103, plus OMN-15392):
  id, description, source, linear_dod_text, checks, execution_scope, status,
  evidence_artifact

Security constraints: _MAX_STRING_LENGTH = 10000, _MAX_LIST_ITEMS = 1000.

Validation rules: items whose only check type is ``file_exists`` are
rejected with the shared ``SOLE_FILE_EXISTS_ERROR_TOKEN`` message. Items
with no checks remain valid. Pairing ``file_exists`` with a stronger check
is structurally permitted, but its receipt is still downgraded to ADVISORY
by the runtime receipt gate.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from omnibase_core.enums.ticket.enum_dod_check_type import EnumDodCheckType
from omnibase_core.enums.ticket.enum_dod_evidence_execution_scope import (
    EnumDodEvidenceExecutionScope,
)
from omnibase_core.models.configuration.model_contract_parameter_defaults import (
    contract_parameter_int,
)
from omnibase_core.models.contracts.ticket.model_dod_evidence_check import (
    ModelDodEvidenceCheck,
)
from omnibase_core.models.contracts.ticket.model_dod_evidence_item import (
    SOLE_FILE_EXISTS_ERROR_TOKEN,
)
from omnibase_core.models.ticket.model_ac_binding import ModelAcBinding
from omnibase_core.models.ticket.model_contract_ac_binding_retirement import (
    ModelContractAcBindingRetirement,
)
from omnibase_core.models.ticket.model_contract_delivered_by import (
    ModelContractDeliveredBy,
)

_MAX_STRING_LENGTH = contract_parameter_int("max_string_length")
_MAX_LIST_ITEMS = contract_parameter_int("max_list_items")

# OMN-20074. The two ``binds_ac`` refusals onex_change_control's
# ``validate-yaml`` adds before it hands a ticket contract to core: it validates
# every item that declares ``binds_ac`` against its OCC-local
# ``ModelDodEvidenceItem``, whose label validator rejects anything but a bare
# criterion label and whose ``ModelDodCheck.check_type`` is a Literal of the
# eight check types below. ModelTicketContract applies both, with the same
# regex and the same set, so a product repo can validate its contracts without
# OCC. They live on the ticket-contract model and not on this item: the goal
# contract event models carry this item with free-form criterion ids in
# ``binds_ac``, which OCC never validates.
BINDS_AC_LABEL_RULE = "DOD_EVIDENCE_BINDS_AC_LABEL"
BINDS_AC_CHECK_TYPE_RULE = "DOD_EVIDENCE_BINDS_AC_CHECK_TYPE"
# Same pattern and same ``re.match`` as OCC's ``_AC_LABEL_ENTRY_RE``.
BINDS_AC_LABEL_RE = re.compile(r"^(AC|DOD)[-_ .]?(\d+)$", re.IGNORECASE)
BINDS_AC_CHECK_TYPES: frozenset[EnumDodCheckType] = frozenset(
    {
        EnumDodCheckType.TEST_EXISTS,
        EnumDodCheckType.TEST_PASSES,
        EnumDodCheckType.FILE_EXISTS,
        EnumDodCheckType.GREP,
        EnumDodCheckType.COMMAND,
        EnumDodCheckType.ENDPOINT,
        EnumDodCheckType.BEHAVIOR_PROVEN,
        EnumDodCheckType.SEMANTIC_GRADING,
    }
)

# OMN-22969, OMN-23758. The integration item rule: a DoD evidence item with at
# least one check observed against a running system (a live behavior probe, an
# endpoint, a lab receipt or a deployed-SHA match), as opposed to a test that
# only reads source.
INTEGRATION_ITEM_RULE = "DOD_EVIDENCE_INTEGRATION_ITEM_MISSING"
INTEGRATION_CHECK_TYPES: frozenset[EnumDodCheckType] = frozenset(
    {
        EnumDodCheckType.BEHAVIOR_PROVEN,
        EnumDodCheckType.ENDPOINT,
        EnumDodCheckType.LAB_RECEIPT,
        EnumDodCheckType.RUNTIME_SHA_MATCH,
    }
)


def is_integration_check_type(check_type: EnumDodCheckType) -> bool:
    """True for a check type observed against a running system."""
    return check_type in INTEGRATION_CHECK_TYPES


class ModelContractDodItem(BaseModel):
    """A single DoD evidence item for ticket contract governance.

    Maps a Definition of Done requirement to executable checks that can be
    run by the receipt gate to verify completion.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(
        ...,
        description="Unique identifier within the contract (e.g., 'dod-001')",
        max_length=50,
    )
    description: str = Field(
        ...,
        description="Human-readable description of the DoD requirement",
        max_length=_MAX_STRING_LENGTH,
    )
    source: Literal["linear", "manual", "generated"] = Field(
        default="generated",
        description="Where this DoD item originated",
    )
    # OMN-18056. WHICH ACCEPTANCE CRITERIA THIS ITEM CLAIMS TO COVER.
    #
    # This model owns the item-level field set the DoD verifier validates
    # contracts against, so a binding declared only on the receipt-gate model
    # would be rejected here as an unknown field. Both models carry it, for
    # the same reason and with the same meaning.
    #
    # See ModelDodEvidenceItem for the measurement that motivated it: the
    # relation between a ticket's acceptance criteria and its evidence was
    # UNDECLARABLE under `extra="forbid"`, so a green verdict could only ever
    # report how many checks passed, never which criterion any covered.
    binds_ac: tuple[str, ...] = Field(
        default=(),
        max_length=_MAX_LIST_ITEMS,
        description=(
            "Acceptance-criterion labels (`AC1`, `DoD2`) from the ticket body "
            "that this evidence item claims to prove. Empty means it claims "
            "none, which is a coverage gap rather than a pass."
        ),
    )
    # OMN-17427: the pinned, possibly-accepted record behind each `binds_ac`
    # label. The DoD verifier reads it; without the field here, a product-repo
    # contract carrying it was refused as an extra input.
    ac_bindings: list[ModelAcBinding] = Field(
        default_factory=list,
        max_length=_MAX_LIST_ITEMS,
        description=(
            "Acceptance-criterion bindings, each pinned to the criterion's "
            "hash and, once accepted, to who accepted it and when. An entry "
            "with no acceptance is a draft, not evidence."
        ),
    )
    # OMN-21220: the append-only way to withdraw a binding a merged item makes,
    # so a product-repo contract can retire a criterion the ticket no longer
    # carries without OCC. Each entry names another item in this contract.
    supersedes_ac_binding: tuple[ModelContractAcBindingRetirement, ...] = Field(
        default=(),
        max_length=_MAX_LIST_ITEMS,
        description=(
            "Bindings on OTHER evidence items in this contract that this item "
            "retires, each naming the item, the criterion label, and why that "
            "item's checks cannot settle that criterion."
        ),
    )
    # OMN-26934: a criterion this change does not prove but another change
    # delivers; the verifier holds the Done write until that change merges.
    delivered_by: tuple[ModelContractDeliveredBy, ...] = Field(
        default=(),
        max_length=_MAX_LIST_ITEMS,
        description=(
            "Criteria this item binds as delivered by another change "
            "(`repo#n`). The criterion counts as bound, so a slice of a "
            "multi-repository ticket passes the criteria-drift check; the "
            "ticket is not Done while any named change is unmerged."
        ),
    )
    linear_dod_text: str | None = Field(
        default=None,
        description="Original DoD text from Linear, if sourced from Linear",
        max_length=_MAX_STRING_LENGTH,
    )
    checks: list[ModelDodEvidenceCheck] = Field(
        default_factory=list,
        description="Executable checks that verify this DoD item",
        max_length=_MAX_LIST_ITEMS,
    )
    execution_scope: EnumDodEvidenceExecutionScope = Field(
        default=EnumDodEvidenceExecutionScope.HOSTED_AND_LOCAL,
        description=(
            "Gate audience authorized to execute this evidence item. "
            "local_done_gate items are not evaluated by hosted compliance."
        ),
    )
    status: Literal["pending", "verified", "failed", "skipped"] = Field(
        default="pending",
        description="Current verification status of this DoD item",
    )
    evidence_artifact: str | None = Field(
        default=None,
        description="Path to evidence artifact (e.g., test output, screenshot)",
        max_length=_MAX_STRING_LENGTH,
    )

    @model_serializer(mode="wrap")
    def _omit_empty_delivered_by(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, JsonValue]:
        """Leave an empty ``delivered_by`` out of the dump (OMN-26934).

        The contract fingerprint hashes the dump, so a fingerprint written
        before the field existed must still recompute equal.
        """
        data: dict[str, JsonValue] = handler(self)
        if not data.get("delivered_by"):
            data.pop("delivered_by", None)
        return data

    @model_validator(mode="after")
    def reject_sole_file_exists_check(self) -> ModelContractDodItem:
        """Reject sole-file-existence proof while allowing items with no checks."""
        if not self.checks:
            return self
        types_present = {check.check_type for check in self.checks}
        if types_present == {"file_exists"}:
            msg = (
                f"{SOLE_FILE_EXISTS_ERROR_TOKEN}: file_exists is weak proof and "
                "cannot be the sole check_type for a dod_evidence item. The "
                "receipt file pointing at itself is tautological — the receipt "
                "becomes its own evidence. Replace file_exists with one of: "
                "command, test_passes, endpoint, grep, test_exists. Pairing "
                "file_exists alongside a stronger check is permitted here but "
                "will not pass the runtime receipt gate, which downgrades every "
                "file_exists receipt to ADVISORY and rejects non-PASS receipts."
            )
            raise ValueError(msg)
        return self


__all__ = [
    "BINDS_AC_CHECK_TYPES",
    "INTEGRATION_CHECK_TYPES",
    "INTEGRATION_ITEM_RULE",
    "is_integration_check_type",
    "BINDS_AC_CHECK_TYPE_RULE",
    "BINDS_AC_LABEL_RE",
    "BINDS_AC_LABEL_RULE",
    "ModelContractDodItem",
]
