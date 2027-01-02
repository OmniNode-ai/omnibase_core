# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""TicketContract model for contract-driven ticket execution.

Provides the main contract model for the /ticket-work skill automation system.

OMN-10064 / OMN-9582: Extended to absorb all OCC-local fields from
onex_change_control.models.model_ticket_contract (the "dual model" problem).
After this merge, OCC converts its local ModelTicketContract to a re-export.

Mutability audit 2026-04-27: OCC callers confirmed — no caller uses hash()
or frozen semantics on ModelTicketContract. Callers reviewed:
  onex_change_control/src/onex_change_control/scripts/validate_yaml.py
  onex_change_control/src/onex_change_control/validation/ (pattern-only, no model mutation)
  omniclaude/plugins/onex/skills/_lib/contract_generator/generate_contract.py
Safe to keep mutable (not frozen). Merged model uses extra="forbid" matching
OCC strict mode.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from typing import Any, ClassVar

import yaml
from pydantic import (
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

from omnibase_core.enums.enum_contract_completeness import EnumContractCompleteness
from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.enums.enum_proof_class import EnumProofClass
from omnibase_core.enums.ticket import (
    PHASE_ALLOWED_ACTIONS,
    EnumTicketAction,
    EnumTicketPhase,
    EnumTicketStepStatus,
)
from omnibase_core.enums.ticket.enum_contract_interface_surface import (
    EnumContractInterfaceSurface,
)
from omnibase_core.models.configuration.model_contract_parameter_defaults import (
    contract_parameter_int,
)
from omnibase_core.models.errors.model_onex_error import ModelOnexError
from omnibase_core.models.ticket.model_clarifying_question import (
    ModelClarifyingQuestion,
)
from omnibase_core.models.ticket.model_contract_delivered_by import AC_LABEL_RE
from omnibase_core.models.ticket.model_contract_dod_item import (
    BINDS_AC_CHECK_TYPE_RULE,
    BINDS_AC_CHECK_TYPES,
    BINDS_AC_LABEL_RE,
    BINDS_AC_LABEL_RULE,
    INTEGRATION_ITEM_RULE,
    ModelContractDodItem,
    is_integration_check_type,
)
from omnibase_core.models.ticket.model_emergency_bypass import ModelEmergencyBypass
from omnibase_core.models.ticket.model_evidence_requirement import (
    ModelEvidenceRequirement,
)
from omnibase_core.models.ticket.model_gate import ModelGate
from omnibase_core.models.ticket.model_golden_path import ModelGoldenPath
from omnibase_core.models.ticket.model_interface_consumed import (
    ModelInterfaceConsumed,
)
from omnibase_core.models.ticket.model_interface_provided import (
    ModelInterfaceProvided,
)
from omnibase_core.models.ticket.model_requirement import ModelRequirement
from omnibase_core.models.ticket.model_ticket_completion_predicate import (
    is_ticket_complete,
)
from omnibase_core.models.ticket.model_ticket_draft import ModelTicketDraft
from omnibase_core.models.ticket.model_ticket_standard_form_fields import (
    ModelTicketStandardFormFields,
)
from omnibase_core.models.ticket.model_verification_step import ModelVerificationStep
from omnibase_core.utils.util_contract_schema_version import (
    validate_contract_schema_version,
)
from omnibase_core.utils.util_decorators import allow_dict_str_any, allow_string_id

# Security constraints (matching OCC values to prevent DoS)
_MAX_STRING_LENGTH = contract_parameter_int("max_string_length")
_MAX_LIST_ITEMS = contract_parameter_int("max_list_items")
_MAX_DOD_EVIDENCE_ITEMS = 10000

# OMN-23758. Schema 1.1.0 is the one standard ticket form. A contract that
# declares it is held to the standard-form rules below; 1.0.0 files validate
# unchanged. Every rule names its code in the refusal.
STANDARD_FORM_SCHEMA_VERSION = "1.1.0"
STANDARD_FORM_FIELD_MISSING_RULE = "TICKET_STANDARD_FORM_FIELD_MISSING"
STANDARD_FORM_TICKET_ID_RULE = "TICKET_STANDARD_FORM_TICKET_ID_PATTERN"
STANDARD_FORM_DOD_MISSING_RULE = "TICKET_STANDARD_FORM_DOD_EVIDENCE_MISSING"
STANDARD_FORM_FALSIFIER_RULE = "TICKET_STANDARD_FORM_CRITERION_FALSIFIER_MISSING"
STANDARD_FORM_TITLE_RULE = "TICKET_STANDARD_FORM_TITLE_EMPTY"
STANDARD_FORM_CRITERION_ID_RULE = "TICKET_STANDARD_FORM_CRITERION_ID_FORM"
TICKET_ID_RE = re.compile(r"^OMN-\d+$")


@allow_string_id(reason="External Linear ticket identifier (e.g., OMN-1807)")
@allow_dict_str_any(
    reason="Context accumulates arbitrary research data during workflow"
)
class ModelTicketContract(ModelTicketStandardFormFields):
    """Contract model for ticket-driven development workflow.

    This model tracks the complete state of a ticket through its lifecycle,
    from intake through implementation and review. It enforces phase-based
    action restrictions and tracks verification and approval gates.

    OMN-10064 / OMN-9582 merged fields (absorbed from OCC-local model):
        schema_version, summary, is_seam_ticket, interface_change,
        interfaces_touched, evidence_requirements, emergency_bypass,
        golden_path, dod_evidence, contract_completeness.

    Mutability:
        This model is mutable (NOT frozen) to allow state updates during
        workflow execution. Use update_fingerprint() after modifications.
        OCC callers audited 2026-04-27 — none use hash() or frozen semantics.

    Schema Strictness:
        extra="forbid" matches OCC strict mode. The context field retains
        dict[str, Any] intentionally — extra="forbid" applies to top-level
        model fields only, not to values inside typed fields.

    YAML Persistence:
        The contract is designed to be serialized to/from YAML for persistence.
        Use to_yaml() and from_yaml() methods for serialization.
    """

    # =========================================================================
    # OCC-origin merged fields (OMN-10064 / OMN-9582)
    # =========================================================================

    # Schema version for YAML wire format compatibility
    # string-version-ok: YAML/JSON wire; format validated by field_validator
    schema_version: str = Field(
        default="1.0.0",
        description="Schema version (SemVer format, e.g., '1.0.0')",
        max_length=20,
    )

    # Human-readable summary (OCC required → core optional with empty default
    # so existing on-disk YAMLs that omit summary continue to load)
    summary: str = Field(
        default="",
        description="Human-readable summary of the ticket",
        max_length=_MAX_STRING_LENGTH,
    )

    # Seam ticket flag — marks cross-repo interface-touching tickets
    is_seam_ticket: bool = Field(
        default=False,
        description="Whether this ticket touches cross-repo interfaces",
    )

    # Interface change flag — cross-field validated with interfaces_touched
    interface_change: bool = Field(
        default=False,
        description="Whether this ticket changes interface surfaces",
    )

    # Interface surfaces touched; must be empty when interface_change=False
    interfaces_touched: list[EnumContractInterfaceSurface] = Field(
        default_factory=list,
        description="Interface surfaces touched by this ticket",
        max_length=_MAX_LIST_ITEMS,
    )

    # Evidence requirements (what proof is required before Done)
    evidence_requirements: list[ModelEvidenceRequirement] = Field(
        default_factory=list,
        description="Evidence requirements for ticket completion",
        max_length=_MAX_LIST_ITEMS,
    )

    # Emergency bypass (optional — existing YAMLs without it still load)
    emergency_bypass: ModelEmergencyBypass | None = Field(
        default=None,
        description="Emergency bypass configuration (None = not configured)",
    )

    # Golden path event chain test (optional)
    golden_path: ModelGoldenPath | None = Field(
        default=None,
        description=(
            "Optional golden path event chain test declaration. "
            "When present, declares an input-to-output contract test for the "
            "node pipeline associated with this ticket."
        ),
    )

    # DoD evidence items (executable checks for receipt gate)
    dod_evidence: list[ModelContractDodItem] = Field(
        default_factory=list,
        description=(
            "Definition of Done evidence items. Maps Linear DoD bullets "
            "to executable checks for automated verification."
        ),
        max_length=_MAX_DOD_EVIDENCE_ITEMS,
    )

    # OMN-26961: the criteria of the ticket this change delivers. The hand-off
    # criteria-drift check holds the change to these only; the ticket closer still
    # needs every criterion of the ticket bound and proven before Done.
    delivers: tuple[str, ...] = Field(
        default=(),
        description=(
            "Acceptance-criterion labels (`AC2`) this change delivers. Empty means "
            "the change delivers every live criterion of its ticket."
        ),
    )

    # Contract completeness level (drives tooling decisions)
    contract_completeness: EnumContractCompleteness = Field(
        default=EnumContractCompleteness.STUB,
        description="Completeness level of this contract",
    )

    # Proof class (OMN-15911, seam-completion of the OMN-13977 doctrine field).
    # None default — additive, backward-compatible: every existing on-disk
    # contract YAML that omits this key keeps loading unchanged. Mirrors the
    # omnimarket DurableEvidenceGate consumer's seam exactly: that gate reads
    # ``contract.get("proof_class")`` off a RAW yaml-loaded dict (never through
    # this Pydantic model) and branches on the literal string "receipt-bound"
    # (services/receipt_bound_evidence.py, RECEIPT_BOUND_PROOF_CLASS). This
    # field accepts the same literal strings for the full six-value doctrine
    # set rather than a bare ``str``, so a typo'd/invented proof class is
    # rejected at authoring time instead of silently accepted.
    proof_class: EnumProofClass | None = Field(
        default=None,
        description=(
            "Which surface proves this ticket's completion claim: "
            "code-only | receipt-bound | deployed | live-readback | "
            "replay-proven | prod-proven. None when not yet declared."
        ),
    )

    # =========================================================================
    # Original core fields (unchanged by OMN-10064)
    # =========================================================================

    # Ticket identification
    # string-id-ok: External Linear ticket identifier (e.g., OMN-1807)
    ticket_id: str = Field(..., description="External ticket ID (e.g., OMN-1807)")
    title: str = Field(..., description="Ticket title")
    description: str = Field(default="", description="Ticket description")

    # Workflow state
    phase: EnumTicketPhase = Field(
        default=EnumTicketPhase.INTAKE, description="Current workflow phase"
    )

    # Context and research
    # dict-str-any-ok: Context accumulates arbitrary research data during workflow
    context: dict[str, Any] = Field(
        default_factory=dict,
        description="Gathered context including code snippets, docs, etc.",
    )

    # Clarifying questions
    questions: list[ModelClarifyingQuestion] = Field(
        default_factory=list,
        description="Clarifying questions for requirements",
        max_length=_MAX_LIST_ITEMS,
    )

    # Requirements specification
    # OMN-16266: unbounded list on a contract that gets embedded wholesale
    # (node_test_generator_compute copies a full JSON snapshot into its
    # generated output's CONTRACT_MANIFEST plus per-requirement boilerplate,
    # ~4x amplification) and published to Kafka, whose broker enforces a real
    # message.max.bytes far below what client config implies (OMN-16267).
    # Capped to match the DoS-prevention convention already applied to this
    # model's sibling list fields (see _MAX_LIST_ITEMS above).
    requirements: list[ModelRequirement] = Field(
        default_factory=list,
        description="Requirements derived from ticket",
        max_length=_MAX_LIST_ITEMS,
    )

    # Verification and gates
    verification_steps: list[ModelVerificationStep] = Field(
        default_factory=list,
        description="Verification steps to run",
        max_length=_MAX_LIST_ITEMS,
    )
    gates: list[ModelGate] = Field(
        default_factory=list,
        description="Approval gates required",
        max_length=_MAX_LIST_ITEMS,
    )

    # Interface contracts for parallel development
    interfaces_provided: list[ModelInterfaceProvided] = Field(
        default_factory=list,
        description="Interfaces this ticket provides to other tickets",
        max_length=_MAX_LIST_ITEMS,
    )
    interfaces_consumed: list[ModelInterfaceConsumed] = Field(
        default_factory=list,
        description="Interfaces this ticket consumes (may be mocked)",
        max_length=_MAX_LIST_ITEMS,
    )

    # Fingerprinting and timestamps
    contract_fingerprint: str | None = Field(
        default=None, description="SHA256 fingerprint of contract state"
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(tz=UTC),
        description="When the contract was created (UTC)",
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(tz=UTC),
        description="When the contract was last updated (UTC)",
    )

    # ConfigDict rationale (OMN-10064 update):
    # - extra="forbid": matches OCC strict mode. Callers audited — none pass
    #   unknown keys to ModelTicketContract directly. The context field retains
    #   dict[str, Any] for arbitrary workflow-execution keys (extra="forbid"
    #   applies to top-level model fields only).
    # - NOT frozen: The contract is mutated in-place during workflow execution
    #   (phase transitions, fingerprint updates, adding questions/requirements).
    #   OCC callers audited 2026-04-27 — no caller uses hash() or frozen semantics.
    #   Callers must call update_fingerprint() after mutations.
    # - from_attributes=True: Required for pytest-xdist where workers import classes
    #   independently (see Pydantic Model Standards in CLAUDE.md).
    model_config = ConfigDict(
        extra="forbid",
        from_attributes=True,
    )

    # =========================================================================
    # Validators
    # =========================================================================

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, v: str) -> str:
        """Validate schema_version is basic SemVer format (major.minor.patch).

        Rejects:
          - Non-SemVer strings (e.g., "abc", "1.0")
          - Leading zeros (e.g., "01.0.0" per SemVer spec)
          - Pre-release suffixes (e.g., "1.0.0-alpha")
          - Build metadata (e.g., "1.0.0+build")
        """
        return validate_contract_schema_version(v)

    @model_validator(mode="after")
    def _validate_interface_constraints(self) -> ModelTicketContract:
        """Validate that interfaces_touched is empty when interface_change=False.

        Cross-field validator ported from OCC ModelTicketContract:
        if interface_change is False and interfaces_touched is non-empty,
        raise ValidationError. This prevents a logical contradiction where
        surfaces are listed but no interface change is declared.

        interface_change=True with empty interfaces_touched is allowed
        (categorization may be pending at contract creation time).
        """
        if not self.interface_change and self.interfaces_touched:
            msg = (
                "interfaces_touched must be empty when interface_change is false. "
                "If no interfaces are touched, set interfaces_touched to []."
            )
            raise ValueError(msg)
        return self

    @model_serializer(mode="wrap")
    def _omit_empty_delivers(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        """Leave an empty ``delivers`` out of the dump (OMN-26961).

        The contract fingerprint hashes the dump, so a fingerprint written
        before the field existed must still recompute equal.
        """
        data: dict[str, Any] = handler(self)
        if not data.get("delivers"):
            data.pop("delivers", None)
        return data

    @field_validator("delivers")
    @classmethod
    def _validate_delivers_labels(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Each label is an acceptance-criterion label; none repeats (OMN-26961)."""
        labels = tuple(label.strip() for label in value)
        malformed = [label for label in labels if not AC_LABEL_RE.match(label)]
        if malformed:
            rendered = ", ".join(repr(label) for label in malformed)
            msg = f"delivers label is not an acceptance-criterion label: {rendered}"
            raise ValueError(msg)
        normalized = [cls._normalize_criterion_label(label) for label in labels]
        repeated = sorted({n for n in normalized if normalized.count(n) > 1})
        if repeated:
            msg = f"delivers has duplicate labels: {', '.join(repeated)}"
            raise ValueError(msg)
        return labels

    @model_validator(mode="after")
    def _validate_delivers_are_bound(self) -> ModelTicketContract:
        """Each delivered label is bound in this contract (OMN-26961)."""
        bound: set[str] = set()
        for item in self.dod_evidence:
            bound.update(self._normalize_criterion_label(b) for b in item.binds_ac)
            bound.update(
                self._normalize_criterion_label(d.label) for d in item.delivered_by
            )
        missing = [
            label
            for label in self.delivers
            if self._normalize_criterion_label(label) not in bound
        ]
        if missing:
            msg = (
                "delivers names criteria no dod_evidence item binds: "
                f"{', '.join(missing)}"
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_binds_ac_items(self) -> ModelTicketContract:
        """Apply OCC validate-yaml's two refusals to items declaring binds_ac.

        OMN-20074. OCC validates an item against its local model when the item
        carries the ``binds_ac`` key, even an empty list, so the rules key on
        the field being set rather than on it being non-empty:
        every entry must be a bare criterion label, and every check type must
        be one of OCC's eight. Items without ``binds_ac`` are untouched.
        """
        violations: list[str] = []
        for item in self.dod_evidence:
            if "binds_ac" not in item.model_fields_set:
                continue
            malformed = [
                entry for entry in item.binds_ac if not BINDS_AC_LABEL_RE.match(entry)
            ]
            if malformed:
                rendered = ", ".join(repr(entry) for entry in malformed)
                violations.append(
                    f"dod_evidence item {item.id!r}: {BINDS_AC_LABEL_RULE}: "
                    "binds_ac entries must be acceptance-criterion labels "
                    f"(`AC1`, `ac-1`, `DoD2`); rejected: {rendered}"
                )
            refused = sorted(
                {
                    check.check_type.value
                    for check in item.checks
                    if check.check_type not in BINDS_AC_CHECK_TYPES
                }
            )
            if refused:
                allowed = ", ".join(sorted(t.value for t in BINDS_AC_CHECK_TYPES))
                rendered = ", ".join(repr(t) for t in refused)
                violations.append(
                    f"dod_evidence item {item.id!r}: {BINDS_AC_CHECK_TYPE_RULE}: "
                    f"an item that declares binds_ac may use only {allowed}; "
                    f"rejected: {rendered}"
                )
        if violations:
            raise ValueError("; ".join(violations))
        return self

    @model_validator(mode="after")
    def _validate_standard_form(self) -> ModelTicketContract:
        """Hold a schema 1.1.0 contract to the one standard ticket form (OMN-23758).

        Required at 1.1.0: business_brief, parent_ticket_id, parent_ac_label,
        repository, a ``falsifier`` and an explicit ``integrated`` on every
        criterion, a criterion id in the ``AC<n>`` or ``DOD<n>`` label form, a
        ticket id matching ``OMN-<digits>``, a non-empty title and at least one
        dod_evidence item. A contract whose proof_class is not
        ``code-only`` also needs an ``integrated`` criterion bound, through
        ``binds_ac``, to a dod_evidence item with an integration check.
        1.0.0 contracts are not judged by any of this.
        """
        if self._schema_version_tuple() < (1, 1, 0):
            return self
        violations: list[str] = []
        for name in (
            "business_brief",
            "parent_ticket_id",
            "parent_ac_label",
            "repository",
        ):
            value = getattr(self, name)
            if value is None or (isinstance(value, str) and not value.strip()):
                violations.append(
                    f"{STANDARD_FORM_FIELD_MISSING_RULE}: {name} is required "
                    f"at schema {STANDARD_FORM_SCHEMA_VERSION}"
                )
        for name in ("ticket_id", "parent_ticket_id"):
            value = getattr(self, name)
            if value and not TICKET_ID_RE.match(value):
                violations.append(
                    f"{STANDARD_FORM_TICKET_ID_RULE}: {name} {value!r} must "
                    "match OMN-<digits>"
                )
        if not self.title.strip():
            violations.append(f"{STANDARD_FORM_TITLE_RULE}: title must be non-empty")
        if not self.dod_evidence:
            violations.append(
                f"{STANDARD_FORM_DOD_MISSING_RULE}: dod_evidence needs at least "
                "one item"
            )
        criteria = [
            criterion
            for requirement in self.requirements
            for criterion in requirement.acceptance
        ]
        for criterion in criteria:
            if not BINDS_AC_LABEL_RE.fullmatch(criterion.id):
                violations.append(
                    f"{STANDARD_FORM_CRITERION_ID_RULE}: criterion {criterion.id!r} "
                    "id must be an AC<n> or DOD<n> label"
                )
            if not criterion.falsifier:
                violations.append(
                    f"{STANDARD_FORM_FALSIFIER_RULE}: criterion {criterion.id!r} "
                    "has no falsifier"
                )
            if "integrated" not in criterion.model_fields_set:
                violations.append(
                    f"{STANDARD_FORM_FIELD_MISSING_RULE}: criterion "
                    f"{criterion.id!r} must state integrated"
                )
        if self.proof_class is not EnumProofClass.CODE_ONLY and not (
            self._has_bound_integrated_criterion(criteria)
        ):
            violations.append(
                f"dod_evidence: {INTEGRATION_ITEM_RULE}: a contract that is not "
                "code-only needs an integrated criterion bound through binds_ac "
                "to a dod_evidence item with an integration check "
                "(behavior_proven, endpoint, lab_receipt or runtime_sha_match); "
                f"criteria: {', '.join(criterion.id for criterion in criteria) or 'none'}"
            )
        if violations:
            raise ValueError("; ".join(violations))
        return self

    def _schema_version_tuple(self) -> tuple[int, int, int]:
        major, minor, patch = (int(part) for part in self.schema_version.split("."))
        return (major, minor, patch)

    def _has_bound_integrated_criterion(self, criteria: list[Any]) -> bool:
        """True when an integrated criterion is bound to an integration item."""
        integrated = {
            self._normalize_criterion_label(criterion.id)
            for criterion in criteria
            if criterion.integrated
        }
        return any(
            any(is_integration_check_type(check.check_type) for check in item.checks)
            and integrated & {self._normalize_criterion_label(b) for b in item.binds_ac}
            for item in self.dod_evidence
        )

    @staticmethod
    def _normalize_criterion_label(label: str) -> str:
        """Fold ``ac-1``, ``AC 1`` and ``AC1`` to one form, as binds_ac labels do."""
        match = BINDS_AC_LABEL_RE.match(label.strip())
        if match is None:
            return label.strip().lower()
        return f"{match.group(1).lower()}{int(match.group(2))}"

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _enforce_utc_timezone(cls, v: Any) -> Any:
        """Enforce UTC timezone on datetime fields during deserialization.

        Naive datetimes (no timezone info) are assumed UTC and have the UTC
        timezone attached. Datetimes with a non-UTC timezone are converted
        to UTC. Already-UTC datetimes pass through unchanged.
        """
        if not isinstance(v, datetime):
            return v

        if v.tzinfo is None:
            return v.replace(tzinfo=UTC)

        return v.astimezone(UTC)

    @classmethod
    def classify_runtime_change(
        cls,
        touched_paths: list[str] | tuple[str, ...] | set[str] | frozenset[str],
        *,
        deployed_nodes: set[str] | frozenset[str] | None = None,
    ) -> bool:
        """Return True when changed paths require runtime_sha_match evidence.

        The default policy intentionally only looks at paths, so PR and ticket
        tooling can call it before contracts are enriched. ``deployed_nodes`` lets
        callers narrow omnimarket node matches when they have a deployment
        registry; absent that registry, node source paths are treated as deployed
        runtime code.
        """
        for raw_path in touched_paths:
            path = cls._normalize_touched_path(raw_path)
            if not path or cls._is_docs_or_tests_path(path):
                continue
            if path.startswith(("omnibase_infra/src/", "src/omnibase_infra/")):
                return True

            node_name = cls._omnimarket_node_name_from_path(path)
            if node_name and (deployed_nodes is None or node_name in deployed_nodes):
                return True

        return False

    @staticmethod
    def _normalize_touched_path(path: str) -> str:
        return path.strip().replace("\\", "/").lstrip("./")

    @staticmethod
    def _is_docs_or_tests_path(path: str) -> bool:
        if path.endswith((".md", ".rst", ".txt")):
            return True
        if "/docs/" in f"/{path}" or path.startswith("docs/"):
            return True
        test_markers = ("/tests/", "/test/", "/__tests__/", "/fixtures/")
        if any(marker in f"/{path}/" for marker in test_markers):
            return True
        filename = path.rsplit("/", 1)[-1]
        return filename.startswith("test_") or filename.endswith("_test.py")

    @staticmethod
    def _omnimarket_node_name_from_path(path: str) -> str | None:
        markers = (
            "omnimarket/src/omnimarket/nodes/",
            "src/omnimarket/nodes/",
            "src/nodes/",
        )
        for marker in markers:
            if marker not in path:
                continue
            after_marker = path.split(marker, 1)[1]
            node_name = after_marker.split("/", 1)[0]
            if node_name.startswith("node_"):
                return node_name
        return None

    # =========================================================================
    # research_notes as @property (derived from context)
    # =========================================================================

    @property
    def research_notes(self) -> str:
        """Derive research notes from context.

        This is a computed property that extracts research-related information
        from the context dict. It is NOT included in model_dump() output.

        Handles strings, lists, tuples, sets, generators, and any other
        iterable by joining elements with newlines. Non-iterable values
        are coerced via ``str()``.

        Returns:
            Research notes as a string, or empty string if not present.
        """
        notes = self.context.get("research_notes", "")
        if isinstance(notes, str):
            return notes
        if not notes:
            return ""
        # Handle any iterable (list, tuple, set, generator, etc.)
        try:
            return "\n".join(str(n) for n in notes)
        except TypeError:
            # Not iterable -- fall back to str coercion
            return str(notes)

    # =========================================================================
    # Phase Enforcement Methods
    # =========================================================================

    def allowed_actions(self) -> frozenset[EnumTicketAction]:
        """Get the frozenset of actions allowed in the current phase.

        Returns:
            Frozenset of EnumTicketAction enum values (not strings).
        """
        return PHASE_ALLOWED_ACTIONS.get(self.phase, frozenset())

    def assert_action_allowed(self, action: EnumTicketAction | str) -> None:
        """Assert that an action is allowed in the current phase.

        Accepts both enum values and strings for CLI ergonomics.

        Args:
            action: The action to check (enum or string).

        Raises:
            ModelOnexError: If the action is not allowed in the current phase,
                or if the action value is not a valid EnumTicketAction.
        """
        # Reject non-str, non-enum types early to avoid AttributeError downstream
        if not isinstance(action, (str, EnumTicketAction)):
            raise ModelOnexError(
                message=f"Invalid action type: expected str or EnumTicketAction, got {type(action).__name__}",
                error_code=EnumCoreErrorCode.VALIDATION_ERROR,
                action=repr(action),
                valid_actions=[a.value for a in EnumTicketAction],
            )

        # Normalize string input to enum
        if isinstance(action, str):
            try:
                action = EnumTicketAction(action)
            except ValueError as e:
                raise ModelOnexError(
                    message=f"Invalid action: {action!r}",
                    error_code=EnumCoreErrorCode.VALIDATION_ERROR,
                    action=action,
                    valid_actions=[a.value for a in EnumTicketAction],
                ) from e

        allowed = self.allowed_actions()
        if action not in allowed:
            raise ModelOnexError(
                message=(
                    f"Action {action.value!r} is not allowed in phase {self.phase.value!r}. "
                    f"Allowed actions: {[a.value for a in allowed]}"
                ),
                error_code=EnumCoreErrorCode.VALIDATION_ERROR,
                action=action.value,
                phase=self.phase.value,
                allowed_actions=[a.value for a in allowed],
            )

    # =========================================================================
    # Completion Check Methods
    # =========================================================================

    def is_questions_complete(self) -> bool:
        """Check if all required questions have non-empty answers."""
        for q in self.questions:
            if q.required and (not q.answer or not q.answer.strip()):
                return False
        return True

    def is_spec_complete(self) -> bool:
        """Check if specification is complete.

        Requires at least one requirement, and all requirements must have
        at least one acceptance criterion.
        """
        if not self.requirements:
            return False

        for req in self.requirements:
            if not req.acceptance:
                return False

        return True

    def is_proof_linked_complete(self) -> bool:
        """True if all requirements have criterion-level proof linkage.

        Stronger than ``is_spec_complete()``: requires every acceptance
        criterion in every requirement to have at least one proof reference.

        ``is_spec_complete()`` is semantically unchanged by this addition —
        it still only checks that acceptance criteria exist, not that they
        have proofs.

        Returns False if there are no requirements (same semantics as
        ``is_spec_complete()``).
        """
        if not self.requirements:
            return False
        return all(req.is_proof_complete() for req in self.requirements)

    def is_verification_complete(self) -> bool:
        """Check if all blocking verification steps have passed or been skipped."""
        for step in self.verification_steps:
            if step.blocking:
                if step.status not in (
                    EnumTicketStepStatus.PASSED,
                    EnumTicketStepStatus.SKIPPED,
                ):
                    return False
        return True

    def is_gates_complete(self) -> bool:
        """Check if all required gates have been approved."""
        for gate in self.gates:
            if gate.required and gate.status != EnumTicketStepStatus.APPROVED:
                return False
        return True

    def is_done(self) -> bool:
        """Check if ticket is fully complete.

        Requires phase is DONE and all completion checks pass.
        """
        return is_ticket_complete(
            phase_done=self.phase == EnumTicketPhase.DONE,
            questions_complete=self.is_questions_complete(),
            spec_complete=self.is_spec_complete(),
            verification_complete=self.is_verification_complete(),
            gates_complete=self.is_gates_complete(),
        )

    def pending_questions(self) -> list[ModelClarifyingQuestion]:
        """Get questions that still need answers."""
        return [
            q
            for q in self.questions
            if q.required and (not q.answer or not q.answer.strip())
        ]

    def blocking_verification(self) -> list[ModelVerificationStep]:
        """Get blocking verification steps that haven't passed."""
        return [
            step
            for step in self.verification_steps
            if step.blocking
            and step.status
            not in (EnumTicketStepStatus.PASSED, EnumTicketStepStatus.SKIPPED)
        ]

    def pending_gates(self) -> list[ModelGate]:
        """Get gates that still need approval."""
        return [
            gate
            for gate in self.gates
            if gate.required and gate.status != EnumTicketStepStatus.APPROVED
        ]

    # =========================================================================
    # Fingerprinting Methods
    # =========================================================================

    def compute_fingerprint(self) -> str:
        """Compute a 16-character hex SHA256 fingerprint of the contract.

        A plain hash of the contract (D6 of the standard-tickets plan): sha256
        of the canonical JSON, leaving out only ``contract_fingerprint`` and the
        two timestamps. The timestamps move on every update and every load, so
        hashing them made a written fingerprint never recompute equal. No
        signature, no key: it shows that two copies hold the same contract and
        that a copy was changed after its hash was written, never who wrote it.

        Collision resistance: 16 hex characters = 64 bits of entropy. By the
        birthday paradox, collisions become probable around 2^32 (~4 billion)
        contracts. This is acceptable for per-ticket change detection where
        the practical corpus is orders of magnitude smaller.
        """
        data = self.model_dump(
            mode="json", exclude={"contract_fingerprint", "created_at", "updated_at"}
        )
        canonical = json.dumps(data, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]

    def update_fingerprint(self) -> None:
        """Update the contract fingerprint and the updated_at timestamp.

        The fingerprint does not cover ``updated_at``, so moving it after the
        hash is taken leaves the stored fingerprint equal to a recompute.
        """
        self.contract_fingerprint = self.compute_fingerprint()
        self.updated_at = datetime.now(tz=UTC)

    @classmethod
    def from_draft(cls, draft: ModelTicketDraft, ticket_id: str) -> ModelTicketContract:
        """Build the schema 1.1.0 contract for a draft once the tracker has given it an id.

        Every draft field is carried over by name, the standard-form rules judge
        the result, and the fingerprint is set to the hash of the contract.

        Raises:
            pydantic.ValidationError: When the id or the draft's content breaks
                a standard-form rule (an id outside ``OMN-<digits>``, a contract
                that is not code-only with no integrated criterion bound to an
                integration check).
        """
        contract = cls.model_validate(
            {
                "schema_version": STANDARD_FORM_SCHEMA_VERSION,
                "ticket_id": ticket_id,
                **{
                    name: getattr(draft, name) for name in ModelTicketDraft.model_fields
                },
            }
        )
        contract.update_fingerprint()
        return contract

    def __repr__(self) -> str:
        """Return concise representation for debugging."""
        return (
            f"ModelTicketContract("
            f"id={self.ticket_id!r}, "
            f"phase={self.phase.value!r}, "
            f"questions={len(self.questions)}, "
            f"requirements={len(self.requirements)}, "
            f"verification={len(self.verification_steps)}, "
            f"gates={len(self.gates)}, "
            f"interfaces_provided={len(self.interfaces_provided)}, "
            f"interfaces_consumed={len(self.interfaces_consumed)})"
        )

    # =========================================================================
    # Contract Grace Period (Bootstrap Paradox)
    # =========================================================================

    # Tickets created before this date are exempt from contract requirements.
    # This handles the bootstrap paradox where tickets exist before the
    # ModelTicketContract format was introduced (OMN-5461).
    #
    # Default: 2026-03-19 (the date contract enforcement was first deployed).
    # Override via CONTRACT_REQUIRED_AFTER env var (ISO date, e.g. "2026-04-01").
    CONTRACT_REQUIRED_AFTER: ClassVar[datetime] = datetime.fromisoformat(
        os.environ.get("CONTRACT_REQUIRED_AFTER", "2026-03-19T00:00:00+00:00")
    )

    @classmethod
    def is_contract_required(cls, ticket_created_at: datetime | str) -> bool:
        """Check whether a ticket is required to have a contract.

        Tickets created before CONTRACT_REQUIRED_AFTER get a grace period
        and are NOT required to have a contract. This prevents false failures
        when scanning pre-existing tickets that were created before the
        contract format was introduced.

        Args:
            ticket_created_at: When the ticket was created (datetime or ISO string).

        Returns:
            True if the ticket must have a contract, False if it's in the grace period.
        """
        if isinstance(ticket_created_at, str):
            ticket_created_at = datetime.fromisoformat(ticket_created_at)

        # Ensure timezone-aware comparison
        if ticket_created_at.tzinfo is None:
            ticket_created_at = ticket_created_at.replace(tzinfo=UTC)

        return ticket_created_at >= cls.CONTRACT_REQUIRED_AFTER

    # =========================================================================
    # YAML Serialization
    # =========================================================================

    def to_yaml(self) -> str:
        """Serialize the contract to YAML.

        Uses mode='json' to ensure datetime and enum serialization.
        """
        data = self.model_dump(mode="json")
        return yaml.dump(data, default_flow_style=False, sort_keys=False)

    @classmethod
    def from_yaml(cls, yaml_str: str) -> ModelTicketContract:
        """Deserialize a contract from YAML.

        Args:
            yaml_str: YAML string to parse.

        Returns:
            ModelTicketContract instance.

        Raises:
            ModelOnexError: If YAML parsing or validation fails.
        """
        try:
            data = yaml.safe_load(yaml_str)
        except yaml.YAMLError as e:
            raise ModelOnexError(
                message=f"Failed to parse YAML: {e}",
                error_code=EnumCoreErrorCode.CONFIGURATION_PARSE_ERROR,
            ) from e

        if not isinstance(data, dict):
            raise ModelOnexError(
                message=f"Expected dict from YAML, got {type(data).__name__}",
                error_code=EnumCoreErrorCode.VALIDATION_ERROR,
            )

        try:
            return cls.model_validate(data)
        except ValidationError as e:
            raise ModelOnexError(
                message=f"Contract validation failed: {e}",
                error_code=EnumCoreErrorCode.VALIDATION_ERROR,
            ) from e


# Alias for cleaner imports
TicketContract = ModelTicketContract

__all__ = [
    "STANDARD_FORM_CRITERION_ID_RULE",
    "STANDARD_FORM_DOD_MISSING_RULE",
    "STANDARD_FORM_FALSIFIER_RULE",
    "STANDARD_FORM_FIELD_MISSING_RULE",
    "STANDARD_FORM_SCHEMA_VERSION",
    "STANDARD_FORM_TICKET_ID_RULE",
    "STANDARD_FORM_TITLE_RULE",
    "TICKET_ID_RE",
    "ModelTicketContract",
    "TicketContract",
]
