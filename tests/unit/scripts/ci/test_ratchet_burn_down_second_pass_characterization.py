# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Characterization tests for the second OMN-20559 ratchet burn-down pass.

They pin the behaviour of every module the pass edits, are committed and run on
the unchanged code first, and must pass unchanged after the refactor.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from omnibase_core.models.container.model_onex_container import ModelONEXContainer
from omnibase_core.models.ticket.model_ticket_workflow_state import (
    ModelTicketWorkflowState,
)
from omnibase_core.utils.util_ticket_workflow_persistence import (
    persist_workflow_state_locally,
    workflow_state_to_yaml,
)
from omnibase_core.validation.scripts import validate_string_versions

REPO_ROOT = Path(__file__).resolve().parents[4]

pytestmark = pytest.mark.unit


def _load_script() -> ModuleType:
    path = REPO_ROOT / "scripts/validation/validate-string-versions.py"
    spec = importlib.util.spec_from_file_location("_string_versions_script", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # the script imports its sibling ``timeout_utils`` by bare name
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(path.parent))
        spec.loader.exec_module(module)
    return module


def test_persist_writes_the_state_and_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ONEX_STATE_DIR", str(tmp_path))
    state = ModelTicketWorkflowState(ticket_id="OMN-1", title="t")
    target = tmp_path / "tickets" / "OMN-1" / "contract.yaml"
    reference = tmp_path / "reference"
    reference.write_text("x")

    persist_workflow_state_locally("OMN-1", state)
    persist_workflow_state_locally("OMN-1", state)

    assert target.read_text() == workflow_state_to_yaml(state)
    assert [p.name for p in target.parent.iterdir()] == ["contract.yaml"]
    assert target.stat().st_mode == reference.stat().st_mode


def test_container_with_performance_cache_has_no_cache_or_monitor(
    tmp_path: Path,
) -> None:
    container = ModelONEXContainer(
        enable_performance_cache=True,
        cache_dir=tmp_path,
        enable_service_registry=False,
    )

    assert container.enable_performance_cache is True
    assert container.tool_cache is None
    assert container.performance_monitor is None


@pytest.mark.parametrize(
    "module", [validate_string_versions, _load_script()], ids=["package", "script"]
)
@pytest.mark.parametrize(
    ("content", "passes"),
    [
        ("name: a\n", True),
        ('contract_version: "1.0.0"\n', False),
        ("", True),
        ("a: [\n", False),
    ],
    ids=["clean", "string-version", "empty", "invalid-yaml"],
)
def test_string_version_yaml_verdict(
    tmp_path: Path, module: ModuleType, content: str, passes: bool
) -> None:
    target = tmp_path / "contract.yaml"
    target.write_text(content)
    validator = module.StringVersionValidator()

    assert validator.validate_yaml_file(target) is passes
    assert bool(validator.errors) is not passes
