# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""The hardcoded-model guard is a required validator of the spec (OMN-21147).

The spec is what a governed repository is scanned against. A validator the spec
does not list can be missing from a repository without any gap being reported.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omnibase_core.enums.enum_validator_requirement_gap_kind import (
    EnumValidatorRequirementGapKind,
)
from omnibase_core.models.validation.model_validator_requirement_gap import (
    ModelValidatorRequirementGap,
)
from omnibase_core.validation.validator_requirements_consumer import (
    ValidatorRequirementsConsumer,
)

pytestmark = pytest.mark.unit

_REPO_ROOT = Path(__file__).resolve().parents[2]
_VALIDATOR = "hardcoded-model-config"
_HOOK_ONLY = """\
repos:
  - repo: https://github.com/OmniNode-ai/omnibase_core
    rev: fixture
    hooks:
      - id: check-hardcoded-model-config-compute
"""
_CI_FORMS = {
    "module": (
        "- run: python -m omnibase_core.validation.hardcoded_model_config."
        "runtime_hardcoded_model_config --all\n"
    ),
    "reusable": (
        "uses: OmniNode-ai/omnimarket/.github/workflows/"
        "hardcoded-model-config-reusable.yml@fixture\n"
    ),
}


def _gaps(repo_name: str, root: Path) -> list[ModelValidatorRequirementGap]:
    consumer = ValidatorRequirementsConsumer.from_canonical()
    return [
        gap
        for gap in consumer.scan_repo(repo_name=repo_name, repo_root=root)
        if gap.validator == _VALIDATOR
    ]


def _repo(root: Path, *, pre_commit: str, workflow: str) -> Path:
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".pre-commit-config.yaml").write_text(pre_commit, encoding="utf-8")
    (root / ".github" / "workflows" / "ci.yml").write_text(workflow, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "repo_name", ["omnibase_core", "omnimarket", "omnibase", "knowledge_base"]
)
def test_unwired_repo_reports_both_gaps(repo_name: str, tmp_path: Path) -> None:
    root = _repo(tmp_path, pre_commit="repos: []\n", workflow="on: push\n")

    assert {gap.kind for gap in _gaps(repo_name, root)} == {
        EnumValidatorRequirementGapKind.MISSING_PRE_COMMIT,
        EnumValidatorRequirementGapKind.MISSING_CI_WORKFLOW,
    }


@pytest.mark.parametrize("form", sorted(_CI_FORMS))
def test_wired_repo_reports_no_gap(form: str, tmp_path: Path) -> None:
    root = _repo(tmp_path, pre_commit=_HOOK_ONLY, workflow=_CI_FORMS[form])

    assert _gaps("omnimarket", root) == []


def test_naming_the_baseline_file_is_not_running_the_guard(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        pre_commit=_HOOK_ONLY,
        workflow="- run: scan --exclude 'hardcoded_model_config_baseline.yaml'\n",
    )

    assert [gap.kind for gap in _gaps("omnimarket", root)] == [
        EnumValidatorRequirementGapKind.MISSING_CI_WORKFLOW
    ]


def test_omnibase_core_itself_is_wired() -> None:
    consumer = ValidatorRequirementsConsumer.from_canonical()

    assert _VALIDATOR in consumer.validators
    assert _gaps("omnibase_core", _REPO_ROOT) == []
