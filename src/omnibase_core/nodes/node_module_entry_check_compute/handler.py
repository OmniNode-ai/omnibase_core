# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Pure judgement of ``python -m`` targets against the accepted list."""

from __future__ import annotations

from omnibase_core.enums.enum_module_entry_state import EnumModuleEntryState
from omnibase_core.models.nodes.module_entry_check.model_module_entry_check_input import (
    ModelModuleEntryCheckInput,
)
from omnibase_core.models.nodes.module_entry_check.model_module_entry_check_report import (
    ModelModuleEntryCheckReport,
)
from omnibase_core.models.nodes.module_entry_check.model_module_entry_target import (
    ModelModuleEntryTarget,
)
from omnibase_core.nodes.node_module_entry_check_compute.matcher_module_entry import (
    command_targets,
)


class NodeModuleEntryCheckCompute:
    """Refuse a target without an entry point; the list may only shrink."""

    def handle(
        self, request: ModelModuleEntryCheckInput
    ) -> ModelModuleEntryCheckReport:
        """Judge the supplied command files without I/O or node state."""
        problems: list[str] = []
        accepted: set[tuple[str, str]] = set()
        for number, line in enumerate(request.baseline_source.splitlines(), start=1):
            if not line.strip() or line.startswith("#"):
                continue
            path, separator, module = line.partition("\t")
            if not (separator and path and module.strip()):
                problems.append(
                    f"malformed baseline line {number}: expected <file><TAB><module>"
                )
                continue
            accepted.add((path, module.strip()))
        judged = 0
        not_judged: list[ModelModuleEntryTarget] = []
        refused: list[ModelModuleEntryTarget] = []
        listed: list[ModelModuleEntryTarget] = []
        for file in request.files:
            targets, error = command_targets(file, request.scanned_packages)
            if error:
                problems.append(error)
            for target in targets:
                state = request.module_states.get(
                    target.module, EnumModuleEntryState.NOT_JUDGED
                )
                if state is EnumModuleEntryState.NOT_JUDGED:
                    not_judged.append(target)
                    continue
                judged += 1
                if state is EnumModuleEntryState.NO_ENTRY:
                    key = (target.path, target.module)
                    (listed if key in accepted else refused).append(target)
        used = {(target.path, target.module) for target in listed}
        if not judged:
            problems.append(
                "judged no target: no python -m call named a readable module of "
                "a scanned package"
            )
        return ModelModuleEntryCheckReport(
            judged=judged,
            not_judged=tuple(not_judged),
            refused=tuple(refused),
            listed=tuple(listed),
            stale=tuple(
                f"{path}\t{module}" for path, module in sorted(accepted - used)
            ),
            problems=tuple(problems),
        )
