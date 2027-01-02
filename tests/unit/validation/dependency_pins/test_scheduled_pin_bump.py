# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Scheduled dependency pin bump on a fixture consumer tree (OMN-22360).

A consumer two releases behind is due, its bump moves the git source tag, every
core hook revision and the declared companion file, and the bumped tree (relocked)
passes the dependency-pin check with exit 0. A consumer on the newest release is
not due and the bump changes nothing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from omnibase_core.models.dependency_pins.model_dependency_hook_history import (
    ModelDependencyHookHistory,
)
from omnibase_core.models.dependency_pins.model_dependency_pin_facts_request import (
    ModelDependencyPinFactsRequest,
)
from omnibase_core.models.dependency_pins.model_dependency_pin_facts_result import (
    ModelDependencyPinFactsResult,
)
from omnibase_core.models.dependency_pins.model_dependency_release_inventory import (
    ModelDependencyReleaseInventory,
)
from omnibase_core.models.precommit_pins.model_precommit_rev_time import (
    ModelPrecommitRevTime,
)
from omnibase_core.nodes.node_dependency_pin_bump_effect.runtime_dependency_pin_bump import (
    main as bump_main,
)
from omnibase_core.nodes.node_dependency_pins_check_effect.handler import (
    NodeDependencyPinsCheckEffect,
)
from omnibase_core.nodes.node_dependency_pins_check_effect.runtime_dependency_pin_due import (
    run as due_run,
)
from omnibase_core.nodes.node_dependency_pins_check_effect.runtime_dependency_pins_check import (
    build_container,
)
from omnibase_core.nodes.node_dependency_pins_check_effect.runtime_dependency_pins_check import (
    run as check_run,
)

pytestmark = pytest.mark.unit

OLD_TAG = "dev-20261110125852-e6bc5e13e9e7"
NEW_TAG = "dev-20261203045553-09b9b9ee1610"
CORE_URL = "https://github.com/OmniNode-ai/omnibase_core"
NEWEST = 85
VERSIONS = tuple(f"0.47.{n}" for n in range(80, NEWEST + 1))
# Releases are cut at 200, 300, ... : OLD_TAG sits after the first, NEW_TAG after the last.
RELEASE_TIMES = tuple(100 * n for n in range(1, len(VERSIONS) + 1))
REV_TIMES = {OLD_TAG: 150, NEW_TAG: 10_000}
PRECOMMIT = """repos:
  - repo: {url}
    rev: {tag}
    hooks:
      - id: first
  - repo: {url}
    rev: {tag}
    hooks:
      - id: second
"""
WORKFLOW = (
    "jobs:\n  pins:\n    uses: OmniNode-ai/omnibase_core/.github/workflows/"
    "dependency-pins.yml@{tag}\n    with:\n      omnibase-core-ref: {tag}\n"
)


class _Facts(NodeDependencyPinsCheckEffect):
    """In-memory release inventory and hook history of the core repository."""

    def handle(
        self, request: ModelDependencyPinFactsRequest
    ) -> ModelDependencyPinFactsResult:
        return ModelDependencyPinFactsResult(
            inventories=tuple(
                ModelDependencyReleaseInventory(repo=r, versions=VERSIONS)
                for r in request.repos
            ),
            hook_histories=tuple(
                ModelDependencyHookHistory(
                    url=url,
                    rev_times=tuple(
                        ModelPrecommitRevTime(repo=url, rev=pin.rev, committed_at=when)
                        for pin in request.hook_pins
                        if (when := REV_TIMES.get(pin.rev)) is not None
                    ),
                    release_times=RELEASE_TIMES,
                )
                for url in {pin.repo for pin in request.hook_pins}
            ),
        )


def _lock(version: str) -> str:
    return f'version = 1\n\n[[package]]\nname = "omnibase-core"\nversion = "0.47.{version}"\n'


def _tree(tmp_path: Path, tag: str, locked: int) -> tuple[Path, Path]:
    root = tmp_path / "consumer"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        '[project]\nname = "omnibase-infra"\ndependencies = ["omnibase-core>=0.47.60,<0.48"]\n\n'
        f'[tool.uv.sources]\nomnibase-core = {{ git = "{CORE_URL}.git", tag = "{tag}" }}\n',
        "utf-8",
    )
    (root / "uv.lock").write_text(_lock(str(locked)), "utf-8")
    (root / ".pre-commit-config.yaml").write_text(
        PRECOMMIT.format(url=CORE_URL, tag=tag), "utf-8"
    )
    (root / ".github" / "workflows" / "ci.yml").write_text(
        WORKFLOW.format(tag=tag), "utf-8"
    )
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "version: 1\nrepos:\n  - name: omnibase_infra\n    owner: OmniNode-ai\n"
        "    pin_sites: []\n    dependency_pin:\n      companions: [.github/workflows/ci.yml]\n",
        "utf-8",
    )
    return root, manifest


def _due(root: Path, capsys: pytest.CaptureFixture[str]) -> str:
    code = due_run(
        [str(root), "--repo", "omnibase_infra"],
        container=build_container(facts_source=_Facts()),
    )
    assert code == 0
    return capsys.readouterr().out


def _bump(root: Path, manifest: Path) -> int:
    return bump_main(
        [
            "--manifest",
            str(manifest),
            "--repo",
            "omnibase_infra",
            "--repo-root",
            str(root),
            "--dependency-tag",
            NEW_TAG,
        ]
    )


def test_two_releases_behind_is_due_and_the_bump_branch_validates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, manifest = _tree(tmp_path, OLD_TAG, locked=NEWEST - 2)
    out = _due(root, capsys)
    assert out.splitlines()[0] == "due=true"
    assert "release_behind" in out
    assert _bump(root, manifest) == 0
    changed = capsys.readouterr().out
    assert {Path(m).name for m in re.findall(r"CHANGED: (\S+)", changed)} == {
        "pyproject.toml",
        ".pre-commit-config.yaml",
        "ci.yml",
    }
    assert OLD_TAG not in (root / "pyproject.toml").read_text("utf-8")
    assert (root / ".pre-commit-config.yaml").read_text("utf-8").count(NEW_TAG) == 2
    workflow = (root / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    assert f"dependency-pins.yml@{NEW_TAG}" in workflow
    assert f"omnibase-core-ref: {NEW_TAG}" in workflow
    assert OLD_TAG not in workflow
    # the workflow's `uv lock` step moves the locked version to the newest release
    (root / "uv.lock").write_text(_lock(str(NEWEST)), "utf-8")
    code = check_run(
        [str(root), "--repo", "omnibase_infra"],
        container=build_container(facts_source=_Facts()),
    )
    assert code == 0, capsys.readouterr().out


def test_on_the_newest_release_nothing_is_due_and_nothing_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, manifest = _tree(tmp_path, NEW_TAG, locked=NEWEST)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert _due(root, capsys).splitlines() == ["due=false"]
    assert _bump(root, manifest) == 0
    assert capsys.readouterr().out == ""
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_a_hook_rev_that_is_not_a_dev_tag_is_left_alone(tmp_path: Path) -> None:
    root, manifest = _tree(tmp_path, OLD_TAG, locked=NEWEST - 2)
    exempt = "1c9566e2c249" + "d" * 28
    config = root / ".pre-commit-config.yaml"
    config.write_text(
        config.read_text("utf-8")
        + f"  - repo: {CORE_URL}\n    rev: {exempt}\n    hooks:\n      - id: third\n",
        "utf-8",
    )
    assert _bump(root, manifest) == 0
    text = config.read_text("utf-8")
    assert f"rev: {exempt}\n" in text
    assert text.count(NEW_TAG) == 2
