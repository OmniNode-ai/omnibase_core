# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""ValidatorHardcodedModelLiterals -- the generic-format entry for K6 families O, G, F, P, S, H and B (OMN-21537).

``ValidatorBase`` entry over :mod:`omnibase_core.validation.checker_hardcoded_model_literals`:
it loads ``contracts/hardcoded_model_literals.validation.yaml`` as the validator contract,
reads each file and hands its path and text to the pure checker. The three repository
facts (organisation, registry repositories, lab hosts) are constructor arguments. A fact
not supplied is read, when the rules are first used, from the home the gate reads it
from: the repository layer contract the P row names and the private vocabulary. So the
validator runtime, which builds this class with no arguments, judges G, P and H too. An
empty value supplied by the caller leaves its family inert.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from functools import cached_property
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import ClassVar

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.handlers.handler_private_vocabulary_resolution import (
    build_container,
    capture_environment,
    resolve_private_vocabulary,
)
from omnibase_core.models.common.model_validation_issue import ModelValidationIssue
from omnibase_core.models.contracts.subcontracts.model_validator_rule import (
    ModelValidatorRule,
)
from omnibase_core.models.contracts.subcontracts.model_validator_subcontract import (
    ModelValidatorSubcontract,
)
from omnibase_core.models.dependency_direction.model_repo_layer_map import (
    ModelRepoLayerMap,
)
from omnibase_core.models.validation.model_hardcoded_literal_rule_set import (
    ModelHardcodedLiteralRuleSet,
)
from omnibase_core.utils.util_safe_yaml_loader import load_yaml_content_as_model
from omnibase_core.validation.checker_hardcoded_model_literals import (
    check_text,
    load_rule_set,
)
from omnibase_core.validation.checker_rule_parameters import rule_string
from omnibase_core.validation.hardcoded_model_config.models import (
    ModelHardcodedModelConfigPolicy,
)
from omnibase_core.validation.validator_base import ValidatorBase


def _packaged_policy() -> ModelHardcodedModelConfigPolicy:
    """The policy shipped in the scanner package: the text forms the checker reads."""
    package = resources.files("omnibase_core.validation.hardcoded_model_config")
    return load_yaml_content_as_model(
        package.joinpath("policy.yaml").read_text("utf-8"),
        ModelHardcodedModelConfigPolicy,
    )


def registry_layer_map(
    rules: Sequence[ModelValidatorRule], root: Traversable | None = None
) -> ModelRepoLayerMap:
    """The repository layer contract the P row names: organisation and repositories."""
    by_family = {rule_string(rule, "family"): rule for rule in rules}
    relative = rule_string(by_family["P"], "registry_contract")
    node = root or resources.files("omnibase_core")
    for part in relative.split("/"):
        node = node.joinpath(part)
    try:
        text = node.read_text("utf-8")
    except OSError as exc:
        raise ModelOnexError(
            message=f"{relative}: unreadable: {exc}",
            error_code=EnumCoreErrorCode.FILE_READ_ERROR,
        ) from exc
    return load_yaml_content_as_model(text, ModelRepoLayerMap)


def _lab_host_names() -> tuple[str, ...]:
    """The lab host names the gate judges with: the policy plus the private vocabulary."""
    # Imported here: the gate runtime imports the scan module, which imports this one.
    from omnibase_core.validation.hardcoded_model_config.runtime_hardcoded_model_config import (
        load_policy,
    )

    container = build_container()
    vocabulary = resolve_private_vocabulary(
        container,
        "hardcoded_model_config_lab_denylist",
        environment=capture_environment(container),
        now=datetime.now(UTC),
    )
    return load_policy(vocabulary).lab_host_names


class ValidatorHardcodedModelLiterals(ValidatorBase):
    """Refuse operational numbers, first-party URLs, locations, lists, stamps and budgets in code."""

    validator_id: ClassVar[str] = "hardcoded_model_literals"

    def __init__(
        self,
        contract: ModelValidatorSubcontract | None = None,
        *,
        github_org: str | None = None,
        repository_names: Iterable[str] | None = None,
        host_names: Iterable[str] | None = None,
        text_forms: ModelHardcodedModelConfigPolicy | None = None,
    ) -> None:
        super().__init__(contract)
        self._github_org = github_org
        self._repository_names = (
            None if repository_names is None else tuple(repository_names)
        )
        self._host_names = None if host_names is None else tuple(host_names)
        self._text_forms = text_forms

    @cached_property
    def rule_set(self) -> ModelHardcodedLiteralRuleSet:
        """The rule rows and facts this validator judges with."""
        forms = self._text_forms or _packaged_policy()
        github_org = self._github_org
        repository_names = self._repository_names
        if github_org is None or repository_names is None:
            layer_map = registry_layer_map(self.contract.rules)
            if github_org is None:
                github_org = layer_map.github_org
            if repository_names is None:
                repository_names = tuple(entry.repo for entry in layer_map.repos)
        host_names = _lab_host_names() if self._host_names is None else self._host_names
        return load_rule_set(
            self.contract.rules,
            github_org=github_org,
            repository_names=repository_names,
            host_names=host_names,
            python_suffixes=forms.python_suffixes,
            slash_comment_suffixes=forms.slash_comment_suffixes,
            no_comment_suffixes=forms.no_comment_suffixes,
            exclude_patterns=self.contract.exclude_patterns,
        )

    def _validate_file(
        self,
        path: Path,
        contract: ModelValidatorSubcontract,
    ) -> tuple[ModelValidationIssue, ...]:
        text = path.read_text(encoding="utf-8", errors="replace")
        return check_text(path.as_posix(), text, self.rule_set)


if __name__ == "__main__":
    sys.exit(ValidatorHardcodedModelLiterals.main())
