# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""NodeNodePurityCheckCompute — node-purity validation COMPUTE handler.

Pure and deterministic: source text arrives on the request; the filesystem
walk and read happen in the runtime, never here. A node's declared kind comes
from the ``contract.yaml`` entries of the request. The checking logic lives in
``omnibase_core.validation.validator_node_purity``.

Ticket: OMN-21520.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from omnibase_core.enums.enum_node_kind import EnumNodeKind
from omnibase_core.models.nodes.node_purity_check.model_node_purity_check_finding import (
    ModelNodePurityCheckFinding,
)
from omnibase_core.models.nodes.node_purity_check.model_node_purity_check_input import (
    ModelNodePurityCheckInput,
)
from omnibase_core.models.nodes.node_purity_check.model_node_purity_check_output import (
    ModelNodePurityCheckOutput,
)
from omnibase_core.validation.validator_node_purity import (
    ValidatorNodePurity,
    declared_kind_from_contract,
)

__all__ = ["NodeNodePurityCheckCompute"]


class NodeNodePurityCheckCompute:
    """COMPUTE handler that checks (path, source) pairs for node-purity violations."""

    def handle(self, request: ModelNodePurityCheckInput) -> ModelNodePurityCheckOutput:
        """Return every node-purity violation in the supplied source files."""
        validator = ValidatorNodePurity()
        contracts = {
            PurePosixPath(file.path).parent: file
            for file in request.files
            if PurePosixPath(file.path).name == "contract.yaml"
        }

        def kind_of(path: str) -> EnumNodeKind | None:
            for parent in PurePosixPath(path).parents:
                contract = contracts.get(parent)
                if contract is not None:
                    return declared_kind_from_contract(contract.source, contract.path)
            return None

        return ModelNodePurityCheckOutput(
            violations=tuple(
                ModelNodePurityCheckFinding(
                    file=str(violation.file),
                    line=violation.line,
                    column=violation.column,
                    rule=violation.rule.value,
                    message=violation.message,
                )
                for file in request.files
                for violation in validator.check_source(
                    Path(file.path), file.source, declared_kind=kind_of(file.path)
                )
            )
        )
