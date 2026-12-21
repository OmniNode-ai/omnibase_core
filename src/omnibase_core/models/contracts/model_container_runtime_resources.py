# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The requests, limits and declared need of one container of a node's workload (OMN-28035, OMN-27559).

``requests`` and ``limits`` are what the renderer writes into the container's manifest. ``need`` is
the least the container runs on, measured (a peak read from the container's cgroup, for example), and
is never written into a manifest: a limit below it is refused, whether the contract default or a
settings store override sets it, so a store row cannot cap a service under what it needs (the
2026-12-07 ruling's class, OMN-27559). A request above its limit is refused as Kubernetes refuses it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.contracts.model_runtime_resource_quantities import (
    ModelRuntimeResourceQuantities,
    cpu_millicores,
    memory_bytes,
)

_MEASURE: dict[str, Callable[[str], Decimal]] = {
    "cpu": cpu_millicores,
    "memory": memory_bytes,
}
BOUNDS: tuple[str, ...] = ("requests", "limits")
RESOURCES: tuple[str, ...] = tuple(_MEASURE)


class ModelContainerRuntimeResources(BaseModel):
    """One container's requests and limits (rendered) and its declared need (checked, never rendered)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    requests: ModelRuntimeResourceQuantities = Field(
        default_factory=ModelRuntimeResourceQuantities,
        description="What the scheduler reserves for the container.",
    )
    limits: ModelRuntimeResourceQuantities = Field(
        default_factory=ModelRuntimeResourceQuantities,
        description="The most the container may use; memory above it is an OOM kill.",
    )
    need: ModelRuntimeResourceQuantities = Field(
        default_factory=ModelRuntimeResourceQuantities,
        description="The least the container runs on, from measurement; a limit below it is refused.",
    )

    @model_validator(mode="after")
    def _bounds_agree(self) -> ModelContainerRuntimeResources:
        for resource, measure in _MEASURE.items():
            request = getattr(self.requests, resource)
            limit = getattr(self.limits, resource)
            need = getattr(self.need, resource)
            if request is not None and limit is not None:
                if measure(request) > measure(limit):
                    raise ValueError(
                        f"{resource} request {request} is above its limit {limit}"
                    )
            if need is not None and limit is not None:
                if measure(limit) < measure(need):
                    raise ValueError(
                        f"{resource} limit {limit} is below the declared need {need}"
                    )
        return self

    def with_overrides(
        self, overrides: Mapping[str, Mapping[str, str]]
    ) -> ModelContainerRuntimeResources:
        """This container's resources with ``overrides`` (bound -> resource -> quantity) laid over them.

        The result is validated again, so an override below the declared need, above a limit or not
        a quantity raises a ``ValidationError``. A bound or resource outside requests/limits and
        cpu/memory raises ``ModelOnexError``.
        """
        unknown_bounds = sorted(set(overrides) - set(BOUNDS))
        if unknown_bounds:
            raise ModelOnexError(
                message=f"override bounds {unknown_bounds} are not one of {list(BOUNDS)}",
                error_code=EnumCoreErrorCode.INVALID_CONFIGURATION,
            )
        document = self.model_dump(mode="json")
        for bound, quantities in overrides.items():
            unknown_resources = sorted(set(quantities) - set(RESOURCES))
            if unknown_resources:
                raise ModelOnexError(
                    message=f"override {bound} resources {unknown_resources} are not one of {list(RESOURCES)}",
                    error_code=EnumCoreErrorCode.INVALID_CONFIGURATION,
                )
            document[bound] = {**document[bound], **dict(quantities)}
        return ModelContainerRuntimeResources.model_validate(document)

    def as_manifest(self) -> dict[str, dict[str, str]]:
        """The manifest ``resources`` block: requests and limits with the quantities set; the need is not rendered."""
        block: dict[str, dict[str, str]] = {}
        for bound in BOUNDS:
            quantities = getattr(self, bound).as_manifest()
            if quantities:
                block[bound] = quantities
        return block


__all__ = ["BOUNDS", "RESOURCES", "ModelContainerRuntimeResources"]
