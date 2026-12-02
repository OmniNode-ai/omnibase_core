# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""ModelDodReceipt — proof artifact for a single dod_evidence check run.

A receipt is the **only** acceptable proof that a ticket's DoD check was
executed. The receipt-gate CI check (`validator_receipt_gate`) blocks
merge on any PR whose linked ticket contract has dod_evidence items
without corresponding PASS receipts.

Design rule: ticket contracts declare intent (what must be proved).
Receipts declare fact (what was proved, when, by whom, with what output).
A ticket is not Done without every declared check having a PASS receipt.

``goal_id`` optionally binds a receipt to a goal; omitted values default to
``None`` so existing receipts continue to parse unchanged.

Receipts are stored at:
    onex_change_control/drift/dod_receipts/<OMN-XXXX>/<evidence-item-id>/<check-type>.yaml

The path encodes ticket → evidence item → check, mirroring the contract
structure so lookup is O(1) path traversal, not search.

Adversarial invariants (OMN-9786, Centralized Transition Policy)
----------------------------------------------------------------
The receipt is the canonical "did this actually happen" probe artifact.
Four invariants are enforced by ``enforce_adversarial_invariants`` to keep
self-attested or structurally-weak proof from satisfying the gate:

1. ``verifier == runner`` (self-attestation) AND ``status == PASS`` →
   status auto-downgraded to ``ADVISORY``. Independent verification is
   required for PASS. ``FAIL`` and ``PENDING`` are preserved — they
   carry distinct meaning that ADVISORY would erase. Identity strings
   are compared after stripping surrounding whitespace, so
   ``"worker-A"`` and ``"worker-A "`` cannot be used to bypass this
   rule. This includes ``disposition`` receipts: the verifier is the
   calling lane, never the engine.
2. ``check_type == "file_exists"`` AND ``status == PASS`` → status
   auto-downgraded to ``ADVISORY``. File presence proves a write, not
   that the behavior under test occurred. ``FAIL`` and ``PENDING`` are
   preserved for the same reason as Rule 1.
3. ``check_type in {command, test_passes, endpoint, grep}`` AND empty
   ``probe_stdout`` AND ``status != PENDING`` → ``ValueError``. An
   executable check that produced no captured output is
   indistinguishable from "never ran". ``PENDING`` is exempt because by
   definition the probe was allocated but not yet executed — empty
   stdout is the correct representation.
4. ``schema_version`` must be a valid SemVer 2.0.0 string (per the
   official regex inlined as ``_SEMVER_RE``; mirrors
   ``SEMVER_PATTERN`` in :mod:`omnibase_core.validation.phases`).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from omnibase_core.constants.constants_goal_admission import _REPOSITORY_RE
from omnibase_core.enums.governance.enum_evidence_class import EnumEvidenceClass
from omnibase_core.enums.ticket.enum_diff_attestation import EnumDiffAttestation
from omnibase_core.enums.ticket.enum_receipt_status import EnumReceiptStatus
from omnibase_core.models.contracts.ticket.model_proof_packet import ModelProofPacket
from omnibase_core.models.primitives.model_semver import ModelSemVer
from omnibase_core.utils.util_contract_schema_version import (
    validate_contract_schema_version,
)

_TICKET_ID_RE = re.compile(r"^OMN-\d+$")
_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_SHA256_RE = re.compile(r"^(?:sha256:)?[0-9a-f]{64}$")
# A full git object id: 40 hex for a SHA-1 repository, 64 for SHA-256.
_TREE_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_GOAL_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
# SemVer 2.0.0 — official regex from https://semver.org/#is-there-a-suggested-regular-expression-regex-to-check-a-semver-string
# Rejects leading zeros in numeric core (e.g. "01.0.0"), allows pre-release
# identifiers with dot-separated alphanumerics and hyphens (e.g. "1.0.0-rc.1"),
# and allows build metadata containing hyphens (e.g. "1.0.0+build-7"). Inlined
# here to avoid a contracts-models → validation circular import.
_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)

# check_types whose proof requires captured stdout. Listed here (not in the
# validator body) so the policy is grep-able and easy to extend.
# ``runtime_readback`` (OMN-14168) is the RUNTIME_OPS class's read-only live
# probe — an empty readback is indistinguishable from "never ran", so it is
# held to the same non-empty-stdout bar as the other executable proofs (G3).
EXECUTABLE_CHECK_TYPES = frozenset(
    {"command", "test_passes", "endpoint", "grep", "runtime_readback"}
)

# check_types whose proof is structurally weak (file presence only). The
# transition policy demotes these to ADVISORY regardless of verifier identity.
WEAK_PROOF_CHECK_TYPES = frozenset({"file_exists"})


class ModelDodReceipt(BaseModel):
    """Receipt proving a single dod_evidence check was run for a ticket.

    Frozen. Every field except ``actual_output``, ``exit_code``,
    ``duration_ms``, and ``pr_number`` is required — there is no such thing
    as an "aspirational" receipt. If a receipt exists on disk, it asserts
    the check ran with the recorded outcome.

    A receipt is consumed by the receipt-gate CI check at PR merge time
    and by ``node_dod_verify`` at ticket-close time. Both treat absence
    as identical to FAIL.

    The four adversarial fields (``schema_version``, ``verifier``,
    ``probe_command``, ``probe_stdout``) make the receipt resistant to
    self-attestation and "file written = work done" loopholes. See module
    docstring for the policy enforced by ``enforce_adversarial_invariants``.
    """

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        from_attributes=True,
    )

    schema_version: str = Field(
        ...,
        description=(
            "SemVer 2.0.0 string for the receipt schema. Pins downstream "
            "consumers so future field additions can negotiate compatibility "
            "instead of silently dropping fields. Validated by the official "
            "SemVer 2.0.0 regex (see ``_SEMVER_RE``)."
        ),
    )
    ticket_id: str | None = Field(
        default=None,
        description=(
            "Linear correlation for a ticket-bound receipt. None only for a "
            "UUID goal receipt with complete repository and subject binding."
        ),
    )
    # string-id-ok: goal ids are opaque caller-issued identifiers (delegate correlation id, lane or session goal), not always UUIDs
    goal_id: str | None = Field(
        default=None,
        min_length=1,
        description="Goal this receipt proves. None for receipts without a goal binding.",
    )

    # OR.2: new goal receipts bind to one repository and immutable contract
    # revision. Ticket-only legacy receipts leave all three fields absent.
    repository: str | None = Field(
        default=None,
        description="Canonical owner/repository identity of the receipt subject.",
    )
    contract_revision: UUID | None = Field(
        default=None,
        description="Immutable revision identity of the goal contract.",
    )
    contract_schema_version: ModelSemVer | None = Field(
        default=None,
        description="Declared version of the goal contract that was checked.",
    )
    attempt_id: UUID | None = Field(
        default=None,
        description="Immutable pre-execution goal attempt identity.",
    )
    attempt_sequence: int | None = Field(
        default=None,
        ge=1,
        description="Durable goal-partition attempt allocation sequence.",
    )
    attempt_result_sha256: str | None = Field(
        default=None,
        description="Digest of the selected immutable attempt result.",
    )
    artifact_sha256: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Digests of the independently retained attempt artifacts.",
    )

    @field_validator("goal_id")
    @classmethod
    def _goal_id_must_contain_non_whitespace(cls, value: str | None) -> str | None:
        """Reject an optional goal ID that contains no identity characters."""
        if value is not None and not value.strip():
            raise ValueError(
                "goal_id must contain at least one non-whitespace character"
            )
        return value

    # string-id-ok: evidence item IDs are human-readable slugs from the contract YAML (e.g., 'dod-001'), not UUIDs
    evidence_item_id: str = Field(
        ..., min_length=1, description="dod_evidence[].id this receipt covers"
    )
    check_type: str = Field(
        ...,
        min_length=1,
        description="dod_evidence[].checks[].check_type this receipt executed",
    )
    check_value: str = Field(
        ...,
        min_length=1,
        description="The original check_value from the contract (for audit parity)",
    )
    status: EnumReceiptStatus = Field(
        ...,
        description=(
            "PASS, FAIL, ADVISORY, or PENDING. Absence of a receipt is also "
            "treated as FAIL. May be auto-downgraded to ADVISORY by the "
            "transition policy (see module docstring)."
        ),
    )
    run_timestamp: datetime = Field(
        ..., description="UTC timestamp when the check was executed"
    )
    commit_sha: str = Field(
        ...,
        description=(
            "Git commit SHA the check was executed against. Used by the "
            "receipt-gate to reject stale receipts that predate the PR head."
        ),
    )
    tree_sha: str | None = Field(
        default=None,
        description=(
            "Git tree object id of ``commit_sha`` (``git rev-parse "
            "<commit>^{tree}``), full length, OMN-19050. Two commits with the "
            "same tree ran the same code, so the supersession guard compares "
            "trees when both records carry one and refuses a PASS that restates "
            "a FAIL over the same tree. None on receipts written before the "
            "field existed, and the guard then falls back to ``commit_sha``."
        ),
    )
    runner: str = Field(
        ...,
        min_length=1,
        description=(
            "Who/what ran the check — agent name, worker ID, human login, or "
            "CI job identifier. Used for audit + friction attribution."
        ),
    )
    verifier: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description=(
            "Identity that verified the probe output. For ``PASS`` "
            "receipts it must differ from ``runner`` — self-attestation "
            "(verifier == runner, comparison is whitespace-stripped) "
            "auto-downgrades to ADVISORY. ``FAIL`` and ``PENDING`` are "
            "preserved regardless of verifier identity."
        ),
    )
    probe_command: str = Field(
        ...,
        max_length=10000,
        description=(
            "Literal command/probe executed (e.g., 'gh pr checks 123'). "
            "Recorded so audits can replay the probe."
        ),
    )
    probe_stdout: str = Field(
        ...,
        max_length=1_000_000,
        description=(
            "Literal captured stdout from the probe. Required (non-empty) "
            "for executable check_types: command, test_passes, endpoint, "
            "grep. May be empty for file_exists and other check_types that "
            "produce no output."
        ),
    )
    actual_output: str | None = Field(
        default=None,
        description=(
            "Truncated output from the check (stdout, HTTP body, file content). "
            "Large outputs should be stored in a sibling file and referenced here "
            "via path. None is allowed when the check produces no output. "
            "Distinct from ``probe_stdout`` (the literal captured stream); "
            "``actual_output`` may be a structured / truncated rendering for "
            "legacy classifiers that read it instead of ``probe_stdout``."
        ),
    )
    exit_code: int | None = Field(
        default=None,
        description="Exit code for command-type checks. None when not applicable.",
    )
    duration_ms: int | None = Field(
        default=None,
        ge=0,
        description="Wall-clock duration in milliseconds. None when not measured.",
    )
    pr_number: int | None = Field(
        default=None,
        ge=1,
        description=(
            "PR number this receipt was produced for. Used to correlate receipts "
            "to merge gate invocations. None for receipts not tied to a PR."
        ),
    )
    contract_sha256: str | None = Field(
        default=None,
        description=(
            "SHA-256 digest of contracts/<ticket_id>.yaml used when producing "
            "this receipt. The OCC-first eligibility gate requires this field "
            "and rejects receipts whose digest does not match the pinned OCC "
            "contract. Optional here only for staged migration of historical "
            "Receipt Gate fixtures. Legacy WHOLE-FILE binding (OMN-13888): "
            "grandfathered for receipts minted before per-entry hashing; new "
            "mints bind ``contract_entry_sha256`` instead so appending a later "
            "dod_evidence entry does not invalidate prior receipts."
        ),
    )
    contract_entry_sha256: str | None = Field(
        default=None,
        description=(
            "Per-entry SHA-256 digest (OMN-13888) binding this receipt to the "
            "canonical JSON of its own dod_evidence item plus an immutable "
            "contract header (ticket_id + schema_version), NOT the whole "
            "contract file. Appending dod_evidence entry N+1 does not change "
            "the hash of entries 1..N, so prior receipts remain valid. When "
            "present it is the authoritative binding and takes precedence over "
            "``contract_sha256`` (dual-accept transition). None on legacy "
            "receipts that only bound the whole file."
        ),
    )
    branch: str | None = Field(
        default=None,
        description=(
            "Git branch the check was executed on. Migrated from EvidenceReceipt "
            "(OMN-9792). None when branch information is not available or relevant."
        ),
    )
    working_dir: str | None = Field(
        default=None,
        description=(
            "Absolute path to the working directory where the check ran. Migrated "
            "from EvidenceReceipt (OMN-9792). None when not applicable."
        ),
    )
    proof_packet: ModelProofPacket | None = Field(
        default=None,
        description=(
            "Tiered (L0-L3) evidence-depth packet (OMN-13338). When present, the "
            "receipt gate rejects a receipt whose packet tier is below the tier "
            "required for its ticket class. Optional here so legacy receipts and "
            "receipts whose ticket class carries no tier requirement remain valid; "
            "the per-class tier requirement is enforced at the gate, not on every "
            "receipt unconditionally. F1 autobind (OMN-13317) fills the packet's "
            "source fields (evidence_source_sha, evidence_ticket, verifier)."
        ),
    )
    diff_attestations: list[EnumDiffAttestation] = Field(
        default_factory=list,
        description=(
            "Diff-falsifiable claims this receipt asserts about its own PR "
            "(OMN-13927). Each declared attestation is validated at merge time "
            "against `git diff --name-status <base>...<head>` by "
            "`validator_receipt_diff_consistency`; a contradicted attestation "
            "hard-fails the OCC honesty gate. This is the authoritative, "
            "forward-looking trigger — the gate also honors two high-precision "
            "legacy regexes over `actual_output` for receipts that only carry a "
            "free-text net-new-only claim. Empty (the default) means the receipt "
            "makes no diff-falsifiable claim and the check does not fire."
        ),
    )
    evidence_class: EnumEvidenceClass | None = Field(
        default=None,
        description=(
            "Provenance class of this proof surface (OMN-13024). When set to "
            "UI_DASHBOARD the receipt-gate requires a Playwright proxy-origin "
            "network trace and rejects direct curl/wget/httpx probes. When set "
            "to BACKEND a direct HTTP probe is accepted (opt-out of the UI gate). "
            "When set to RUNTIME_OPS (OMN-14168) the receipt asserts a no-source-"
            "change runtime-ops fix and MUST carry the runtime-ops mutation block "
            "below with no ``pr_number``. None lets the gate infer the class from "
            "the probe_command."
        ),
    )
    mutation_command: str | None = Field(
        default=None,
        max_length=10000,
        description=(
            "RUNTIME_OPS only (OMN-14168): the exact live-ops command that was "
            "applied (e.g. 'kubectl -n onex-dev patch deployment omnidash "
            "--type strategic ...', a restart, or a config repair). Distinct from "
            "``probe_command`` which is the read-only readback. Required when "
            "``evidence_class == RUNTIME_OPS``."
        ),
    )
    mutation_verb: str | None = Field(
        default=None,
        description=(
            "RUNTIME_OPS only (OMN-14168): the parsed verb of ``mutation_command``. "
            "Must be a member of the GOVERNED runtime-ops verb allowlist "
            "(contracts/runtime_ops_verb_allowlist.yaml). ``git`` and image-digest "
            "promotion are intentionally excluded — a source change produces a "
            "diff and therefore a PR, which routes through the normal merged-PR "
            "gate instead of this class. Required when "
            "``evidence_class == RUNTIME_OPS``."
        ),
    )
    target_identity: str | None = Field(
        default=None,
        max_length=2000,
        description=(
            "RUNTIME_OPS only (OMN-14168): the mutated runtime object "
            "(lane / namespace / deployment / pod / node id) the readback was "
            "taken against, e.g. 'onex-dev/Deployment/omnidash'. Re-read live at "
            "gate time (Surface B) to reject a stale/replayed readback. Required "
            "when ``evidence_class == RUNTIME_OPS``."
        ),
    )
    no_source_change: bool = Field(
        default=False,
        description=(
            "RUNTIME_OPS only (OMN-14168): asserts the fix produced NO repo diff "
            "and NO PR. MUST be True when ``evidence_class == RUNTIME_OPS`` — a "
            "runtime-ops close waives only the merged-PR requirement, and only for "
            "genuine no-source-change ops. A source change has a diff and routes "
            "through the normal PR gate."
        ),
    )
    prevention_followup: str | None = Field(
        default=None,
        max_length=2000,
        description=(
            "RUNTIME_OPS only (OMN-14168, G5 recurrence ratchet): a linked "
            "recurrence-prevention follow-up (a GitOps/declarative guardrail "
            "ticket id or PR URL). Required when ``evidence_class == RUNTIME_OPS`` "
            "so the no-PR-ops hatch cannot become a comfortable permanent bypass — "
            "the hatch is for emergency runtime recovery, not steady-state no-PR "
            "ops. Mirrors the DEFECT_PREVENTION_GATE repair-to-ratchet rule."
        ),
    )

    host: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description=(
            "Lab proof (OMN-19998): the lab host the probe ran on, e.g. 'h053'. "
            "None on receipts that name no host; a Lab proof record requires it."
        ),
    )
    known_good: str | None = Field(
        default=None,
        min_length=1,
        max_length=1000,
        description=(
            "Lab proof (OMN-19998): the known-good answer the check passed on, "
            "one line. None on receipts that carry no grader or check proof."
        ),
    )
    known_bad: str | None = Field(
        default=None,
        min_length=1,
        max_length=1000,
        description=(
            "Lab proof (OMN-19998): the known-bad answer the check failed on, "
            "one line. None on receipts that carry no grader or check proof."
        ),
    )

    @field_validator("host", "known_good", "known_bad")
    @classmethod
    def _validate_lab_proof_line(cls, v: str | None) -> str | None:
        if v is not None and (v != v.strip() or "\n" in v or "\r" in v):
            raise ValueError("must be one line with no surrounding whitespace")
        return v

    @field_validator("branch")
    @classmethod
    def _validate_branch(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError(
                "branch must be non-blank when provided; use None for unknown"
            )
        return v

    @field_validator("working_dir")
    @classmethod
    def _validate_working_dir(cls, v: str | None) -> str | None:
        if v is not None and not v.startswith("/"):
            raise ValueError("working_dir must be an absolute path (start with '/')")
        return v

    @field_validator("runner", "verifier")
    @classmethod
    def _normalize_identity(cls, v: str) -> str:
        """Strip surrounding whitespace and reject whitespace-only identities.

        Without normalization, ``runner="worker-A"`` and
        ``verifier="worker-A "`` (note trailing space) would compare
        unequal under Rule 1, allowing self-attestation to bypass the
        ADVISORY downgrade. Normalizing here means every consumer of the
        receipt sees a single canonical form.
        """
        normalized = v.strip()
        if not normalized:
            raise ValueError("runner/verifier must contain non-whitespace characters")
        return normalized

    @field_validator("ticket_id")
    @classmethod
    def _validate_ticket_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if not _TICKET_ID_RE.match(v):
            raise ValueError(f"ticket_id must match OMN-\\d+, got: {v!r}")
        return v

    @field_validator("repository")
    @classmethod
    def _validate_repository(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _REPOSITORY_RE.fullmatch(value):
            raise ValueError("repository must be the canonical owner/repository")
        return value

    @field_validator(
        "contract_schema_version", mode="before", json_schema_input_type=str
    )
    @classmethod
    def _validate_contract_schema_version(cls, value: object) -> ModelSemVer | None:
        if value is None:
            return None
        if isinstance(value, ModelSemVer):
            validate_contract_schema_version(value.to_string())
            return value
        if not isinstance(value, str):
            raise ValueError("contract_schema_version must be a SemVer string")
        validate_contract_schema_version(value)
        return ModelSemVer.parse(value)

    @field_serializer(
        "contract_schema_version", when_used="json", return_type=str | None
    )
    def _serialize_contract_schema_version(
        self, value: ModelSemVer | None
    ) -> str | None:
        return value.to_string() if value is not None else None

    @field_validator("commit_sha")
    @classmethod
    def _validate_commit_sha(cls, v: str) -> str:
        # Explicit length + case checks before regex, so uppercase/short/long
        # strings fail identically on every test-runner configuration.
        if not (7 <= len(v) <= 40):
            raise ValueError(f"commit_sha must be 7-40 hex chars (git SHA), got: {v!r}")
        if not all(c in "0123456789abcdef" for c in v):
            raise ValueError(f"commit_sha must be 7-40 hex chars (git SHA), got: {v!r}")
        if not _SHA_RE.match(v):
            raise ValueError(f"commit_sha must be 7-40 hex chars (git SHA), got: {v!r}")
        return v

    @field_validator("tree_sha")
    @classmethod
    def _validate_tree_sha(cls, v: str | None) -> str | None:
        # Full length only. An abbreviated id can name two different trees,
        # and the guard would then treat two different codebases as one.
        if v is None:
            return None
        if not _TREE_SHA_RE.match(v):
            raise ValueError(
                "tree_sha must be a full lowercase git object id "
                f"(40 or 64 hex chars), got: {v!r}"
            )
        return v

    @field_validator("contract_sha256", "contract_entry_sha256")
    @classmethod
    def _validate_contract_sha256(cls, v: str | None) -> str | None:
        if v is None:
            return None
        normalized = v.strip().lower()
        if not _SHA256_RE.match(normalized):
            raise ValueError(
                "contract hash must be a sha256:<64 lowercase hex> digest "
                "or a bare 64-character lowercase hex digest"
            )
        if not normalized.startswith("sha256:"):
            normalized = f"sha256:{normalized}"
        return normalized

    @field_validator("run_timestamp")
    @classmethod
    def _validate_tz_aware(cls, v: Any) -> datetime:
        if not isinstance(v, datetime):
            raise ValueError(f"run_timestamp must be datetime, got {type(v).__name__}")
        if v.tzinfo is None:
            raise ValueError("run_timestamp must be timezone-aware (UTC)")
        return v.astimezone(UTC)

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, v: str) -> str:
        if not _SEMVER_RE.match(v):
            raise ValueError(
                f"schema_version must be valid SemVer (e.g. '1.0.0'), got: {v!r}"
            )
        return v

    @field_validator("mutation_verb")
    @classmethod
    def _validate_mutation_verb(cls, v: str | None) -> str | None:
        """Reject any ``mutation_verb`` outside the governed runtime-ops allowlist.

        The allowlist is GOVERNED DATA
        (``contracts/runtime_ops_verb_allowlist.yaml``), not hardcoded here, so
        adding/removing a verb is a reviewable governance change (OMN-14168).
        ``git`` and image-digest promotion are intentionally absent — a source
        change produces a diff and therefore a PR, which must route through the
        normal merged-PR gate. Imported lazily so this low-level model module
        never triggers the heavy ``omnibase_core.validation`` package at import
        time.
        """
        if v is None:
            return None
        normalized = v.strip()
        if not normalized:
            raise ValueError("mutation_verb must contain non-whitespace characters")
        # Local import avoids an import-time cycle through the validation package.
        from omnibase_core.utils.util_runtime_ops_verb_loader import (
            load_runtime_ops_verb_allowlist,
        )

        allowlist = load_runtime_ops_verb_allowlist()
        if normalized not in allowlist:
            raise ValueError(
                f"mutation_verb {normalized!r} is not in the governed runtime-ops "
                f"verb allowlist {sorted(allowlist)} "
                "(contracts/runtime_ops_verb_allowlist.yaml). A source change "
                "(git / image-digest promotion) produces a PR and must route "
                "through the normal merged-PR gate, not the RUNTIME_OPS class."
            )
        return normalized

    @model_validator(mode="after")
    def enforce_adversarial_invariants(self) -> ModelDodReceipt:
        """Apply the four-rule Centralized Transition Policy.

        Order matters:

        1. Executable check_types with empty stdout raise immediately —
           the receipt is structurally invalid, not just weak. PENDING
           is exempt: by definition the probe was allocated but not yet
           executed, so empty stdout is the expected representation.
        2. Self-attestation (verifier == runner) downgrades PASS to
           ADVISORY. FAIL and PENDING outcomes are preserved — they
           carry distinct meaning (probe ran and failed; probe queued
           but unexecuted) that ADVISORY would erase.
        3. file_exists (and other weak proof types) downgrade PASS to
           ADVISORY. FAIL and PENDING are preserved for the same reason
           as Rule 2.

        Rule (4) — schema_version SemVer match — is enforced as a field
        validator above, before this method runs.

        RUNTIME_OPS structural invariants (OMN-14168, G2a) are enforced first —
        a receipt that declares ``evidence_class == RUNTIME_OPS`` must carry the
        full runtime-ops mutation block, assert ``no_source_change``, and carry
        NO ``pr_number`` (a PR routes through the normal merged-PR gate). These
        raise ``ValueError`` because a mis-declared runtime-ops receipt is
        structurally invalid, not merely weak.
        """
        goal_binding = any(
            value is not None
            for value in (
                self.repository,
                self.contract_revision,
                self.contract_schema_version,
            )
        )
        if self.ticket_id is None:
            if self.goal_id is None:
                raise ValueError("ticket_id=None requires a goal_id")
            try:
                UUID(self.goal_id)
            except ValueError as exc:
                raise ValueError(
                    "ticket-free goal_id must be a UUID; ticket ids are not synthesized"
                ) from exc
            if not goal_binding or any(
                value is None
                for value in (
                    self.repository,
                    self.contract_revision,
                    self.contract_schema_version,
                )
            ):
                raise ValueError(
                    "ticket-free goal receipts require repository, contract_revision, "
                    "and contract_schema_version"
                )
        elif goal_binding and (
            self.goal_id is None
            or self.repository is None
            or self.contract_revision is None
            or self.contract_schema_version is None
        ):
            raise ValueError(
                "goal-bound ticket receipts require goal_id, repository, "
                "contract_revision, and contract_schema_version together"
            )
        if goal_binding:
            if self.goal_id is None:
                raise ValueError("goal-bound receipts require goal_id")
            try:
                UUID(self.goal_id)
            except ValueError as exc:
                raise ValueError("goal-bound receipt goal_id must be a UUID") from exc
            if len(self.commit_sha) != 40:
                raise ValueError(
                    "goal-bound receipt commit_sha must be a full Git object id"
                )
            if self.tree_sha is None:
                raise ValueError("goal-bound receipts require an exact tree_sha")
            if len(self.tree_sha) != 40:
                raise ValueError(
                    "goal-bound receipt tree_sha must be a full SHA-1 Git object id"
                )
            if self.attempt_id is None or self.attempt_sequence is None:
                raise ValueError(
                    "goal-bound receipts require attempt_id and attempt_sequence"
                )
            if self.attempt_result_sha256 is None:
                raise ValueError("goal-bound receipts require attempt_result_sha256")
            if not _GOAL_SHA256_RE.fullmatch(self.attempt_result_sha256):
                raise ValueError(
                    "attempt_result_sha256 must use sha256:<64 lowercase hex>"
                )
            if any(
                not _GOAL_SHA256_RE.fullmatch(value) for value in self.artifact_sha256
            ):
                raise ValueError(
                    "artifact_sha256 entries must use sha256:<64 lowercase hex>"
                )
        # RUNTIME_OPS structural invariants (G2a). A receipt of this class is a
        # no-PR, no-source-change runtime-ops proof; it must be complete and must
        # not smuggle a PR/source binding in.
        if self.evidence_class is EnumEvidenceClass.RUNTIME_OPS:
            if not self.no_source_change:
                raise ValueError(
                    "evidence_class=RUNTIME_OPS requires no_source_change=True — "
                    "the runtime-ops class waives the merged-PR requirement only "
                    "for genuine no-source-change ops (OMN-14168, G2a)."
                )
            if self.pr_number is not None:
                raise ValueError(
                    "evidence_class=RUNTIME_OPS must not carry a pr_number — work "
                    "with a PR routes through the normal merged-PR gate, not the "
                    "runtime-ops class (OMN-14168, G2a)."
                )
            if self.mutation_verb is None or not self.mutation_verb.strip():
                raise ValueError(
                    "evidence_class=RUNTIME_OPS requires a mutation_verb from the "
                    "governed runtime-ops allowlist (OMN-14168)."
                )
            if self.mutation_command is None or not self.mutation_command.strip():
                raise ValueError(
                    "evidence_class=RUNTIME_OPS requires a mutation_command (the "
                    "exact live-ops command applied) (OMN-14168)."
                )
            if self.target_identity is None or not self.target_identity.strip():
                raise ValueError(
                    "evidence_class=RUNTIME_OPS requires a target_identity (the "
                    "mutated runtime object) (OMN-14168)."
                )
            if self.prevention_followup is None or not self.prevention_followup.strip():
                raise ValueError(
                    "evidence_class=RUNTIME_OPS requires a prevention_followup "
                    "(a GitOps/declarative guardrail ticket or PR) so the no-PR-ops "
                    "hatch cannot become a permanent bypass (OMN-14168, G5)."
                )

        # Rule 3: executable check_types must have non-empty probe_stdout.
        # PENDING is exempt — an unexecuted probe has no stdout by definition.
        if (
            self.status is not EnumReceiptStatus.PENDING
            and self.check_type in EXECUTABLE_CHECK_TYPES
            and not self.probe_stdout.strip()
        ):
            raise ValueError(
                f"probe_stdout required for executable check_type "
                f"{self.check_type!r}; receipts with empty stdout are "
                f"indistinguishable from probes that never ran"
            )

        # Rule 1: self-attestation downgrades PASS to ADVISORY.
        # FAIL and PENDING are preserved — collapsing them into ADVISORY
        # would erase meaningful outcomes (probe failed, probe queued).
        # ``runner`` and ``verifier`` have already been normalized
        # (whitespace-stripped) by ``_normalize_identity``, so a raw ``==``
        # is sufficient and cannot be bypassed by trailing-space padding.
        if self.verifier == self.runner and self.status is EnumReceiptStatus.PASS:
            object.__setattr__(self, "status", EnumReceiptStatus.ADVISORY)

        # Rule 2: weak-proof check_types downgrade PASS to ADVISORY.
        # FAIL and PENDING are preserved for the same reason.
        if (
            self.check_type in WEAK_PROOF_CHECK_TYPES
            and self.status is EnumReceiptStatus.PASS
        ):
            object.__setattr__(self, "status", EnumReceiptStatus.ADVISORY)

        return self


__all__ = [
    "EXECUTABLE_CHECK_TYPES",
    "ModelDodReceipt",
    "WEAK_PROOF_CHECK_TYPES",
]
