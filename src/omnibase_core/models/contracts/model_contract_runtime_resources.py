# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The ``runtime_resources`` block of a node contract: each container's CPU and memory default (OMN-28035).

Operator ruling 2026-12-21T12:03:22Z: a resource limit is configuration. The node contract holds the
default, the settings store overrides it per environment and node, and the renderer
(the omnimarket node ``node_runtime_resources_render_compute``) writes the result into the manifest of every
workload that names the node, so no manifest carries a literal quantity. YAML form, one entry per
container name of the node's workload::

    runtime_resources:
      containers:
        <container name>:
          requests: {cpu: <quantity>, memory: <quantity>}
          limits: {cpu: <quantity>, memory: <quantity>}
          need: {memory: <quantity>}   # measured; a limit below it is refused
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from omnibase_core.models.contracts.model_container_runtime_resources import (
    ModelContainerRuntimeResources,
)

# A container name is an RFC 1123 label, as Kubernetes requires.
_CONTAINER_NAME = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")


class ModelContractRuntimeResources(BaseModel):
    """Each container's resources default, keyed by the container's name in the node's workload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    containers: dict[str, ModelContainerRuntimeResources] = Field(
        min_length=1,
        description="Container name -> its requests, limits and declared need.",
    )

    @field_validator("containers")
    @classmethod
    def _names_are_container_names(
        cls, value: dict[str, ModelContainerRuntimeResources]
    ) -> dict[str, ModelContainerRuntimeResources]:
        bad = sorted(name for name in value if _CONTAINER_NAME.match(name) is None)
        if bad:
            raise ValueError(f"{bad} are not Kubernetes container names")
        return value


__all__ = ["ModelContractRuntimeResources"]
