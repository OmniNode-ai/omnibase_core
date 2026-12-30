# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Judge relayed ledger messages: each names one declared effect and one target."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from omnibase_core.models.nodes.relay_requires_check.model_relay_requires_check_input import (
    ModelRelayRequiresCheckInput,
)
from omnibase_core.models.nodes.relay_requires_check.model_relay_requires_check_output import (
    ModelRelayRequiresCheckOutput,
)

__all__ = ["NodeRelayRequiresCheckCompute", "evaluate_relay_requires"]


class NodeRelayRequiresCheckCompute:
    """Pure check of the rows a ledger writer is about to append."""

    def handle(
        self, request: ModelRelayRequiresCheckInput
    ) -> ModelRelayRequiresCheckOutput:
        """Return one refusal for each cell of a relayed row that breaks the rule."""
        rule = request.rule
        refusals: list[str] = []
        for row in request.rows:
            if row.row_type != rule.row_type or rule.trigger_cell not in row.cells:
                continue
            effects = row.cells.get(rule.effect_cell, ())
            if len(effects) != 1 or effects[0] not in rule.effects:
                refusals.append(
                    f"{rule.rule_name}: {rule.effect_cell}= must be exactly one of "
                    f"{', '.join(rule.effects)}; {rule.fix}"
                )
            targets = row.cells.get(rule.target_cell, ())
            if (
                len(targets) != 1
                or targets[0] in rule.forbidden_targets
                or rule.target_pattern.fullmatch(targets[0]) is None
            ):
                refusals.append(
                    f"{rule.rule_name}: {rule.target_cell}= must be exactly one named "
                    f"target; {rule.fix}"
                )
        return ModelRelayRequiresCheckOutput(refusals=tuple(refusals))


# Stateless, so one instance answers every caller of the function below.
_CHECK = NodeRelayRequiresCheckCompute()


def evaluate_relay_requires(
    *, rule: Mapping[str, object], rows: Sequence[Mapping[str, object]]
) -> dict[str, list[str]]:
    """Run the node over plain JSON, so a caller imports no type from this package.

    A rule or row that does not validate raises ``ValueError``.
    """
    request = ModelRelayRequiresCheckInput.model_validate(
        {"rule": rule, "rows": list(rows)}
    )
    return {"refusals": list(_CHECK.handle(request).refusals)}
