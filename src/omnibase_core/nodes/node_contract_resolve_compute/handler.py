# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""NodeContractResolveCompute — ONEX compute node for contract.resolve.

Wraps ContractMergeEngine to provide the canonical overlay resolution
interface. This is the first implementation to wire overlay_refs and
overlays_applied_count as real, non-stub values.

ONEX node type: COMPUTE
Handler output: result (required for COMPUTE nodes; no events/intents allowed)

Architecture:
    Input:  ModelContractResolveInput
    Output: ModelContractResolveOutput
    Events: onex.contract.resolve.requested / onex.contract.resolve.completed

.. versionadded:: OMN-2754
"""

from __future__ import annotations

import time
from uuid import UUID, uuid4

from omnibase_core.contracts.contract_diff_computer import compute_contract_diff
from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.enums.enum_overlay_scope import EnumOverlayScope
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.factories.factory_contract_profile import ContractProfileFactory
from omnibase_core.merge.contract_merge_engine import ContractMergeEngine
from omnibase_core.models.contracts.model_contract_patch import ModelContractPatch
from omnibase_core.models.contracts.model_handler_contract import ModelHandlerContract
from omnibase_core.models.contracts.model_profile_reference import ModelProfileReference
from omnibase_core.models.events.contract_resolve import (
    ModelContractResolveCompletedEvent,
    ModelContractResolveRequestedEvent,
)
from omnibase_core.models.merge.model_overlay_stack_entry import ModelOverlayStackEntry
from omnibase_core.models.nodes.contract_resolve.model_contract_resolve_input import (
    ModelContractResolveInput,
)
from omnibase_core.models.nodes.contract_resolve.model_contract_resolve_output import (
    ModelContractResolveOutput,
    ModelOverlayRef,
    ModelResolverBuild,
)
from omnibase_core.utils.util_canonical_hash import compute_canonical_hash

__all__ = ["NodeContractResolveCompute"]

# Node version — bump when the resolution algorithm changes.
_NODE_VERSION = "1.1.0"


def _profile_label(ref: ModelProfileReference) -> str:
    """Render a profile reference as ``profile@version`` for error messages."""
    return f"{ref.profile}@{ref.version}"


class NodeContractResolveCompute:
    """Compute node that resolves overlaid contracts via ContractMergeEngine.

    Instantiates a fresh :class:`ContractMergeEngine` backed by
    :class:`ContractProfileFactory` for each resolve call, resolves the base
    profile once, folds each patch onto the running result in list order, and
    returns a :class:`ModelContractResolveOutput` with a canonical SHA-256
    hash. Every patch must extend ``base_profile_ref``; a patch that extends
    another profile or version is refused with a :class:`ModelOnexError`.

    This node:
    - Emits ``onex.contract.resolve.requested`` before processing.
    - Emits ``onex.contract.resolve.completed`` after processing.
    - Wires ``overlay_refs`` and ``overlays_applied_count`` as real values
      (replacing the hardcoded stubs in ContractMergeEngine).

    Thread Safety:
        Each call to :meth:`handle` creates its own engine instance and is
        therefore thread-safe. Do not share :class:`NodeContractResolveCompute`
        instances across threads without external synchronisation.

    Example:
        >>> node = NodeContractResolveCompute()
        >>> output = node.handle(input_model)
        >>> output.resolved_hash  # deterministic SHA-256
        'abc123...'
    """

    def __init__(
        self,
        correlation_id: UUID | None = None,
    ) -> None:
        """Initialise the resolve compute node.

        Args:
            correlation_id: Optional correlation ID propagated to emitted events.
        """
        self._correlation_id = correlation_id
        self._profile_factory = ContractProfileFactory()

    # ─────────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────────

    def handle(
        self, input_model: ModelContractResolveInput
    ) -> ModelContractResolveOutput:
        """Resolve a contract by applying patches onto a base profile.

        Steps:
        1. Emit ``onex.contract.resolve.requested``.
        2. Refuse any patch that does not extend ``base_profile_ref``.
        3. Resolve the base contract once and fold each patch onto the
           running result, in order, via
           :meth:`ContractMergeEngine.merge_with_overlays`.
        4. Compute canonical hashes (resolved + per-patch).
        5. Optionally compute a diff (when ``include_diff=True``).
        6. Build overlay refs (when ``include_overlay_refs=True``).
        7. Emit ``onex.contract.resolve.completed``.
        8. Return :class:`ModelContractResolveOutput`.

        Args:
            input_model: Typed input containing the base profile reference,
                ordered patches, and resolution options.

        Returns:
            :class:`ModelContractResolveOutput` with the merged contract and
            all requested metadata.

        Raises:
            ModelOnexError: If a patch extends a profile (or profile version)
                other than ``input_model.base_profile_ref``, or if the merge
                itself fails.
        """
        self._require_patches_extend_base(input_model)

        run_id = uuid4()
        start_ns = time.perf_counter_ns()

        # 1. Emit requested event
        requested_event = ModelContractResolveRequestedEvent.create(
            run_id=run_id,
            base_profile=input_model.base_profile_ref.profile,
            patch_count=len(input_model.patches),
            correlation_id=self._correlation_id,
        )
        self._emit_event(requested_event)

        # 2. Resolve the base contract once, then fold the patches onto it.
        engine = ContractMergeEngine(
            profile_factory=self._profile_factory,
            correlation_id=self._correlation_id,
        )
        # A synthetic "identity" patch that just references the base profile:
        # it resolves the base without any overrides.
        base_patch = ModelContractPatch(extends=input_model.base_profile_ref)

        # 3. Fold each patch onto the running contract, in list order. Every
        # entry carries the same scope, so the engine keeps list order.
        patch_hashes: list[str] = []
        overlay_refs: list[ModelOverlayRef] = []
        overlays: list[ModelOverlayStackEntry] = []

        for idx, patch in enumerate(input_model.patches):
            # Hash the patch for content-addressed audit trail
            patch_hash = compute_canonical_hash(patch)
            patch_hashes.append(patch_hash)

            overlay_id = patch.name or f"patch_{idx}"
            version = str(patch.node_version) if patch.node_version else "0.0.0"
            overlays.append(
                ModelOverlayStackEntry(
                    overlay_id=overlay_id,
                    overlay_patch=patch,
                    scope=EnumOverlayScope.PROJECT,
                    version=version,
                )
            )

            # Build overlay ref when requested
            if input_model.options.include_overlay_refs:
                overlay_refs.append(
                    ModelOverlayRef(
                        overlay_id=overlay_id,
                        version=version,
                        content_hash=patch_hash,
                        source_ref=None,
                        scope=EnumOverlayScope.PROJECT,
                        order_index=idx,
                    )
                )

        resolved_contract: ModelHandlerContract = engine.merge_with_overlays(
            base_patch, overlays, run_id=run_id
        )

        # 4. Compute canonical hash of the resolved contract
        resolved_hash = compute_canonical_hash(resolved_contract)

        # 5. Optionally compute diff from base to resolved
        diff_str: str | None = None
        if input_model.options.include_diff and input_model.patches:
            base_contract: ModelHandlerContract = engine.merge(
                base_patch, run_id=run_id
            )
            diff_result = compute_contract_diff(base_contract, resolved_contract)
            diff_str = diff_result.to_markdown_table()

        # 6. Build resolver metadata
        resolver_build = ModelResolverBuild(
            node_version=_NODE_VERSION,
            build_hash=compute_canonical_hash(
                {
                    "node_version": _NODE_VERSION,
                    "base_profile": input_model.base_profile_ref.profile,
                    "patch_count": len(input_model.patches),
                }
            ),
        )

        # 7. Emit completed event
        duration_ms = (time.perf_counter_ns() - start_ns) // 1_000_000
        completed_event = ModelContractResolveCompletedEvent.create(
            run_id=run_id,
            resolved_hash=resolved_hash,
            overlays_applied_count=len(input_model.patches),
            overlay_refs=overlay_refs,
            resolver_build=resolver_build,
            duration_ms=int(duration_ms),
            correlation_id=self._correlation_id,
        )
        self._emit_event(completed_event)

        # 8. Return output
        return ModelContractResolveOutput(
            resolved_contract=resolved_contract,
            resolved_hash=resolved_hash,
            patch_hashes=patch_hashes,
            overlay_refs=overlay_refs,
            diff=diff_str,
            resolver_build=resolver_build,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Internal helpers
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _require_patches_extend_base(input_model: ModelContractResolveInput) -> None:
        """Refuse a patch that extends anything but the base profile reference.

        Patches are folded onto one running contract that starts at
        ``base_profile_ref``. A patch written against a different profile (or
        another version of it) has no defined meaning on that contract, so it
        is refused rather than merged against a base it never named.

        Raises:
            ModelOnexError: ``VALIDATION_ERROR`` naming the offending patch
                index, the profile it extends and the base profile.
        """
        base = input_model.base_profile_ref
        for idx, patch in enumerate(input_model.patches):
            if patch.extends != base:
                raise ModelOnexError(
                    message=(
                        f"patches[{idx}] extends "
                        f"{_profile_label(patch.extends)} but base_profile_ref is "
                        f"{_profile_label(base)}; every patch must extend the "
                        "base profile"
                    ),
                    error_code=EnumCoreErrorCode.VALIDATION_ERROR,
                    patch_index=idx,
                    patch_extends=_profile_label(patch.extends),
                    base_profile=_profile_label(base),
                )

    def _emit_event(self, event: object) -> None:  # stub-ok
        """Emit a lifecycle event.

        In the base implementation events are silently discarded (no-op).
        A production container would inject a ProtocolEventBus here via DI.

        Args:
            event: The event model to emit.
        """
        # fallback-ok: no event bus injected — intentional no-op for local dev.
        # Production DI replaces this with ProtocolEventBus.publish(event).
