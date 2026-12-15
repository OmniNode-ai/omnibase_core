# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Shrink-only ratchet of a repository's imperative-contract allowlist (OMN-20918).

Each consuming repository carries its own ``allowlisted_handlers`` list, so no
repository can widen another's. Within one repository the list only ever shrinks: a
change that adds a path the merge base does not carry is refused, and a change that
removes one is admitted. An allowlist file that is absent at the merge base has nothing
to ratchet against; its first landing is a bootstrap and is admitted, reported as such.

A handler that moves keeps its entry (OMN-27213): an added path is admitted only when
git shows the file of a removed merge-base entry renamed to it, one removed entry per
move. A swap of one entry for an unrelated file, or a moved file the merge base never
allowlisted, is still refused.
"""

from __future__ import annotations

import yaml

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.nodes.imperative_contract_guard.model_allowlist_ratchet_input import (
    ModelAllowlistRatchetInput,
)
from omnibase_core.models.nodes.imperative_contract_guard.model_allowlist_ratchet_report import (
    ModelAllowlistRatchetReport,
)


def allowlisted_paths(text: str | None) -> list[str]:
    """Return the ``allowlisted_handlers`` paths of an allowlist text, in file order.

    An absent file, an empty file and a file that is not a mapping carry no path. An
    entry that is not a mapping is refused: a list the ratchet cannot read must not
    be read as shorter than it is.
    """
    if text is None:
        return []
    data = yaml.load(
        text, Loader=yaml.SafeLoader
    )  # SafeLoader, as the source's safe_load
    if not isinstance(data, dict):
        return []
    paths: list[str] = []
    for entry in data.get("allowlisted_handlers", []) or []:
        if not isinstance(entry, dict):
            raise ModelOnexError(
                message=f"allowlisted_handlers entry is not a mapping: {entry!r}",
                error_code=EnumCoreErrorCode.VALIDATION_ERROR,
            )
        path = entry.get("path", "")
        if path:
            paths.append(path)
    return paths


class HandlerImperativeAllowlistRatchet:
    """Decide whether an allowlist change only shrinks the list."""

    def handle(
        self, request: ModelAllowlistRatchetInput
    ) -> ModelAllowlistRatchetReport:
        """Return the paths added and removed against the merge base."""
        head = allowlisted_paths(request.head_text)
        if request.base_text is None:
            return ModelAllowlistRatchetReport(bootstrap=True)
        base = allowlisted_paths(request.base_text)
        base_set = set(base)
        head_set = set(head)
        added = sorted(head_set - base_set)
        removed = sorted(base_set - head_set)
        moved: list[str] = []
        covered: set[str] = set()
        for path in added:
            source = _moved_from(path, removed, covered, request.renamed)
            if source is not None:
                covered.add(source)
                moved.append(path)
        return ModelAllowlistRatchetReport(
            added=[p for p in added if p not in moved],
            removed=[p for p in removed if p not in covered],
            moved=moved,
        )


def _names(repo_path: str, entry: str) -> bool:
    """True when a repository path is exactly the allowlist entry.

    An entry is written relative to the repository root or to its ``src`` source
    root; nothing else matches, so a file elsewhere whose path merely ends in the
    entry cannot stand in for it.
    """
    return repo_path in (entry, f"src/{entry}")


def _moved_from(
    added: str, removed: list[str], covered: set[str], renamed: dict[str, str]
) -> str | None:
    """The removed entry whose file git shows renamed to ``added``, if one is still free."""
    for old, new in sorted(renamed.items()):
        if not _names(new, added):
            continue
        for entry in removed:
            if entry not in covered and _names(old, entry):
                return entry
    return None
