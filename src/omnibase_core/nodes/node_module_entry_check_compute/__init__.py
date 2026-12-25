# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""COMPUTE node refusing ``python -m`` targets with no entry point."""

from omnibase_core.nodes.node_module_entry_check_compute.handler import (
    NodeModuleEntryCheckCompute,
)

__all__ = ["NodeModuleEntryCheckCompute"]
