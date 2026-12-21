# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Protocol for the settings store read the runtime resources renderer makes (OMN-28035)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable


@runtime_checkable
class ProtocolRuntimeResourceOverrides(Protocol):
    """Reads the settings store's runtime resources overrides for one node in one environment.

    Core holds no store address or client, so the package that can reach the store implements this
    and the caller injects it. The answer is ``container -> bound -> resource -> quantity``, with a
    bound of ``requests`` or ``limits`` and a resource of ``cpu`` or ``memory``; it is empty when the
    store holds no override for the node. The store key an operator sets is
    ``<environment>.<node>.<container>.<requests|limits>.<cpu|memory>``. An implementation raises
    when the store cannot be read: an unreadable store is never an empty answer, because an empty
    answer renders the contract default and would silently drop an override.
    """

    def read_runtime_resource_overrides(
        self, environment: str, node_name: str
    ) -> Mapping[str, Mapping[str, Mapping[str, str]]]:
        """Return the node's overrides in the environment, empty when the store holds none."""
        ...


__all__ = ["ProtocolRuntimeResourceOverrides"]
