# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Dispatch plan for the dependency-pin bump (OMN-22360).

The dispatch runtime reads each opted-in repo's clone, extracts the locked
omnibase-core tag, and decides whether to publish a downstream bump or dispatch
the train workflow.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omnibase_core.nodes.node_dependency_pins_check_effect.runtime_dependency_pin_dispatch import (
    run,
)

pytestmark = pytest.mark.unit

TAG_A = "dev-20261213081718-8dc4baccc994"
TAG_B = "dev-20261215040331-5981efaa7543"
CORE_URL = "https://github.com/OmniNode-ai/omnibase_core.git"


def _clone(tmp_path: Path, name: str, tag: str | None) -> Path:
    """Create a clone directory with pyproject.toml and optionally uv.lock."""
    clone = tmp_path / "clones" / name
    clone.mkdir(parents=True)
    (clone / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\n\n'
        f'[tool.uv.sources]\nomnibase-core = {{ git = "{CORE_URL}", tag = "{tag or TAG_A}" }}\n',
        "utf-8",
    )
    if tag is not None:
        sha = "a" * 40
        (clone / "uv.lock").write_text(
            f'version = 1\n\n[[package]]\nname = "omnibase-core"\n'
            f'source = {{ git = "{CORE_URL}?tag={tag}#{sha}" }}\n',
            "utf-8",
        )
    return clone


def _manifest(tmp_path: Path, repos: list[dict[str, str | bool]]) -> Path:
    """Write a manifest yaml with the given repo entries."""
    lines = ["version: 1", "repos:"]
    for repo in repos:
        lines.append(f"  - name: {repo['name']}")
        lines.append(f"    owner: {repo.get('owner', 'OmniNode-ai')}")
        lines.append("    pin_sites: []")
        if repo.get("opted_in", True):
            lines.append("    dependency_pin:")
            lines.append("      companions: []")
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text("\n".join(lines) + "\n", "utf-8")
    return manifest


def _argv(manifest: Path, clones: Path) -> list[str]:
    return [
        "--manifest",
        str(manifest),
        "--clones",
        str(clones),
        "--newest-tag",
        TAG_B,
        "--train-repo",
        "omnimarket",
        "--train-workflow",
        "sibling-pin-train.yml",
    ]


def test_stale_infra_only_triggers_publish_dispatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """infra locks A, omnimemory is NOT opted in, newest is B -> publish dispatch."""
    _clone(tmp_path, "omnibase_infra", TAG_A)
    _clone(tmp_path, "omnimemory", TAG_B)
    manifest = _manifest(
        tmp_path,
        [
            {"name": "omnibase_infra", "opted_in": True},
            {"name": "omnimemory", "opted_in": False},
        ],
    )
    code = run(_argv(manifest, tmp_path / "clones"))
    assert code == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        "stale=omnibase_infra",
        f"dispatch=publish-downstream-pin-bump.yml override_tag={TAG_B}",
    ]


def test_stale_omnimemory_triggers_publish_dispatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """infra and omnimemory both opted in, infra locks B, omnimemory locks A -> publish dispatch."""
    _clone(tmp_path, "omnibase_infra", TAG_B)
    _clone(tmp_path, "omnimemory", TAG_A)
    manifest = _manifest(
        tmp_path,
        [
            {"name": "omnibase_infra", "opted_in": True},
            {"name": "omnimemory", "opted_in": True},
        ],
    )
    code = run(_argv(manifest, tmp_path / "clones"))
    assert code == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        "stale=omnimemory",
        f"dispatch=publish-downstream-pin-bump.yml override_tag={TAG_B}",
    ]


def test_all_current_triggers_train_dispatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """both lock B -> stale is empty, train dispatch fires."""
    _clone(tmp_path, "omnibase_infra", TAG_B)
    _clone(tmp_path, "omnimemory", TAG_B)
    manifest = _manifest(
        tmp_path,
        [
            {"name": "omnibase_infra", "opted_in": True},
            {"name": "omnimemory", "opted_in": True},
        ],
    )
    code = run(_argv(manifest, tmp_path / "clones"))
    assert code == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        "stale=",
        "dispatch=omnimarket/sibling-pin-train.yml",
    ]


def test_missing_lock_entry_returns_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """a clone with no uv.lock entry for omnibase-core -> run returns 1."""
    _clone(tmp_path, "omnibase_infra", None)  # no uv.lock written
    manifest = _manifest(
        tmp_path,
        [
            {"name": "omnibase_infra", "opted_in": True},
        ],
    )
    code = run(_argv(manifest, tmp_path / "clones"))
    assert code == 1
