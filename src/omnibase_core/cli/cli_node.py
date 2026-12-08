# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Packaged node contract resolution helpers for ONEX CLI commands."""

from __future__ import annotations

import importlib.util
from importlib.metadata import entry_points
from pathlib import Path

from omnibase_core.models.cli import model_cli_failure as _fail


def _resolve_packaged_contract(node_name: str) -> Path:
    """Resolve ``node_name`` via ``onex.nodes`` entry points to ``contract.yaml``."""
    fail = _fail.node_failure
    matches = [ep for ep in entry_points(group="onex.nodes") if ep.name == node_name]
    if not matches:
        known = sorted({ep.name for ep in entry_points(group="onex.nodes")})
        raise fail("node_unknown", node_name, known=", ".join(known) or "(none)")
    if len(matches) > 1:
        owners = ", ".join(str(getattr(ep.dist, "name", "?")) for ep in matches)
        raise fail("node_duplicate", node_name, f"registered by {owners}")

    module_path = _entry_point_module(matches[0].value)
    try:
        spec = importlib.util.find_spec(module_path)
    except (ImportError, ValueError) as exc:
        raise fail("node_unresolved", node_name, f"{module_path}: {exc!r}") from exc
    if spec is None:
        raise fail("node_unresolved", node_name, f"{module_path} not found")

    if spec.submodule_search_locations:
        module_dir = Path(next(iter(spec.submodule_search_locations))).resolve()
    elif spec.origin is not None:
        module_dir = Path(spec.origin).resolve().parent
    else:
        raise fail("node_unresolved", node_name, f"{module_path} has no origin")

    contract = module_dir / "contract.yaml"
    if not contract.exists():
        raise fail("node_no_contract", node_name, f"no contract.yaml in {module_dir}")
    return contract


def _entry_point_module(value: str) -> str:
    """Return the importable module portion of an entry-point value."""
    return value.split(":", 1)[0].strip()
