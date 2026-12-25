# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A pull request whose diff changes only version lines needs no evidence (OMN-13912).

The post-release dev version bump changes the project version and the lock's
own-package version line and nothing else, so it can bind no evidence of its
own; the dod-verify job refused it ("carried unchanged from the merge base's
contract; this pull request binds no evidence of its own"). The step extracted
from the workflow runs under bash against a real git history. Any other file,
or any other changed line, keeps the rule.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "receipt-gate.yml"
)
STEP_ID = "version_only"
PYPROJECT = (
    '[project]\nname = "x-pkg"\nversion = "{v}"\ndependencies = ["left-pad>=1.0"]\n'
)
LOCK = (
    "version = 1\n\n"
    '[[package]]\nname = "left-pad"\nversion = "1.0.0"\n\n'
    '[[package]]\nname = "x-pkg"\nversion = "{v}"\nsource = {{ editable = "." }}\n'
)

# Shaped on omnibase_infra#6966: the re-lock moves the runner image identity, so
# the post-release bump also moves two digests and one ephemeral compose tag.
RUNNER_LOCK_PATH = "docker/runners/runner-image.lock.json"
COMPOSE_PATH = "docker/docker-compose.runners-hp051-omnibase-ci-runner-ephemeral.yml"
# Synthetic digests with the real lengths (32 and 24 hex characters).
OLD_ID, NEW_ID = "a" * 32, "b" * 32
OLD_ENV, NEW_ENV = "c" * 24, "d" * 24
RUNNER_LOCK = (
    "{{\n"
    '  "base_image_digest": "sha256:base-image",\n'
    '  "identity_digest": "{identity}",\n'
    '  "image_version": 17,\n'
    '  "shared_env_digest": "{env}",\n'
    '  "uv_version": "0.6.14"\n'
    "}}\n"
)
COMPOSE = (
    "x-runner-base: &runner-base\n"
    "  # A lock change moves this line with it.\n"
    "  image: omninode-runner-hp051-omnibase-ci-runner:v17-{identity}\n"
    '  restart: "no"\n'
)
BASE_RUNNER_FILES = {
    RUNNER_LOCK_PATH: RUNNER_LOCK.format(identity=OLD_ID, env=OLD_ENV),
    COMPOSE_PATH: COMPOSE.format(identity=OLD_ID),
}


def _steps() -> list[dict[str, Any]]:
    return yaml.safe_load(WORKFLOW_PATH.read_text())["jobs"]["dod-verify"]["steps"]


def _step(step_id: str) -> dict[str, Any]:
    return next(step for step in _steps() if step.get("id") == step_id)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env={
            "PATH": "/usr/bin:/bin",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
        },
    ).stdout.strip()


def _run(
    tmp_path: Path,
    head_files: dict[str, str],
    *,
    title: str = "chore(OMN-13912): post-release dev version bump",
    factory: str = "",
    executable: str = "",
) -> tuple[bool, str]:
    workspace = tmp_path / "ws"
    repo = workspace / ".dod-verify" / "head_home" / "x"
    repo.mkdir(parents=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "pyproject.toml").write_text(PYPROJECT.format(v="0.1.0"))
    (repo / "uv.lock").write_text(LOCK.format(v="0.1.0"))
    (repo / "src").mkdir()
    (repo / "src" / "mod.py").write_text("VALUE = 1\n")
    for name, text in BASE_RUNNER_FILES.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    for name, text in head_files.items():
        (repo / name).write_text(text)
    if executable:
        (repo / executable).chmod(0o755)
    _git(repo, "add", ".")
    _git(repo, "commit", "--allow-empty", "-m", "head")
    head = _git(repo, "rev-parse", "HEAD")
    runner = tmp_path / "runner"
    runner.mkdir()
    output = tmp_path / "github_output"
    result = subprocess.run(
        ["bash", "-c", _step(STEP_ID)["run"]],
        env={
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_OUTPUT": str(output),
            "RUNNER_TEMP": str(runner),
            "REPO_SHORT": "x",
            "BASE_SHA": base,
            "HEAD_SHA": head,
            "PR_TITLE": title,
            "FACTORY_TASK_TICKETS": factory,
        },
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lines = output.read_text().splitlines()
    assert lines in (["exempt=true"], ["exempt=false"]), lines
    return lines == ["exempt=true"], result.stdout


BUMP = {
    "pyproject.toml": PYPROJECT.format(v="0.1.1"),
    "uv.lock": LOCK.format(v="0.1.1"),
}


def test_a_version_only_diff_needs_no_evidence(tmp_path: Path) -> None:
    exempt, out = _run(tmp_path, BUMP)
    assert exempt, out
    assert "OMN-13912" in out


def test_a_pyproject_only_version_bump_is_exempt(tmp_path: Path) -> None:
    exempt, out = _run(tmp_path, {"pyproject.toml": BUMP["pyproject.toml"]})
    assert exempt, out


def test_one_source_line_keeps_the_rule(tmp_path: Path) -> None:
    exempt, out = _run(tmp_path, {**BUMP, "src/mod.py": "VALUE = 2\n"})
    assert not exempt
    assert "src/mod.py" in out


def test_a_dependency_change_beside_the_version_keeps_the_rule(
    tmp_path: Path,
) -> None:
    changed = PYPROJECT.format(v="0.1.1").replace("1.0", "2.0")
    exempt, _ = _run(tmp_path, {**BUMP, "pyproject.toml": changed})
    assert not exempt


def test_another_package_version_in_the_lock_keeps_the_rule(tmp_path: Path) -> None:
    lock = LOCK.format(v="0.1.1").replace('version = "1.0.0"', 'version = "1.0.1"')
    exempt, _ = _run(tmp_path, {**BUMP, "uv.lock": lock})
    assert not exempt


def test_an_unchanged_tree_is_not_exempt(tmp_path: Path) -> None:
    exempt, _ = _run(tmp_path, {})
    assert not exempt


def test_a_cited_factory_task_ticket_keeps_the_rule(tmp_path: Path) -> None:
    exempt, _ = _run(tmp_path, BUMP, factory="OMN-13912")
    assert not exempt


RUNNER_BUMP = {
    **BUMP,
    RUNNER_LOCK_PATH: RUNNER_LOCK.format(identity=NEW_ID, env=NEW_ENV),
    COMPOSE_PATH: COMPOSE.format(identity=NEW_ID),
}


def test_a_bump_that_moves_the_runner_image_identity_needs_no_evidence(
    tmp_path: Path,
) -> None:
    exempt, out = _run(tmp_path, RUNNER_BUMP)
    assert exempt, out


def test_a_bump_that_moves_the_runner_lock_digests_alone_needs_no_evidence(
    tmp_path: Path,
) -> None:
    head = {**BUMP, RUNNER_LOCK_PATH: RUNNER_BUMP[RUNNER_LOCK_PATH]}
    exempt, out = _run(tmp_path, head)
    assert exempt, out


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        (RUNNER_LOCK_PATH, '"image_version": 17', '"image_version": 18'),
        (RUNNER_LOCK_PATH, "sha256:base-image", "sha256:other-image"),
        (RUNNER_LOCK_PATH, '"0.6.14"', '"0.6.15"'),
        (RUNNER_LOCK_PATH, "\n}", ',\n  "extra": "1"\n}'),
        (RUNNER_LOCK_PATH, '  "uv_version"', '    "uv_version"'),
        (RUNNER_LOCK_PATH, NEW_ENV, "not-a-digest"),
        (COMPOSE_PATH, 'restart: "no"', 'restart: "always"'),
        (COMPOSE_PATH, "moves this line", "moved this line"),
        (COMPOSE_PATH, "v17-", "v18-"),
        (COMPOSE_PATH, NEW_ID, "0" * 32),
        (COMPOSE_PATH, "omninode-runner-hp051", "other-registry/runner-hp051"),
        (COMPOSE_PATH, '"no"\n', '"no"\n  privileged: true\n'),
    ],
)
def test_any_other_runner_file_change_keeps_the_rule(
    tmp_path: Path, path: str, old: str, new: str
) -> None:
    changed = RUNNER_BUMP[path].replace(old, new)
    assert changed != RUNNER_BUMP[path]
    exempt, out = _run(tmp_path, {**RUNNER_BUMP, path: changed})
    assert not exempt, out


@pytest.mark.parametrize("path", [RUNNER_LOCK_PATH, COMPOSE_PATH])
def test_a_runner_file_mode_change_keeps_the_rule(tmp_path: Path, path: str) -> None:
    exempt, out = _run(tmp_path, RUNNER_BUMP, executable=path)
    assert not exempt
    assert "file mode" in out


def test_a_compose_tag_without_the_runner_lock_keeps_the_rule(
    tmp_path: Path,
) -> None:
    head = {**BUMP, COMPOSE_PATH: RUNNER_BUMP[COMPOSE_PATH]}
    exempt, out = _run(tmp_path, head)
    assert not exempt, out


def test_runner_digests_without_a_version_bump_keep_the_rule(tmp_path: Path) -> None:
    head = {name: RUNNER_BUMP[name] for name in BASE_RUNNER_FILES}
    exempt, out = _run(tmp_path, head)
    assert not exempt, out


def test_a_workflow_change_beside_the_bump_keeps_the_rule(tmp_path: Path) -> None:
    """omnibase_infra#6966 as merged also edited the release job."""
    head = {**RUNNER_BUMP, "src/release.yml": "git add pyproject.toml\n"}
    exempt, out = _run(tmp_path, head)
    assert not exempt
    assert "src/release.yml" in out


def test_the_step_applies_to_any_author_and_gates_the_evidence_steps() -> None:
    ids = [step.get("id") for step in _steps()]
    assert ids.index("writer_pin_only") < ids.index(STEP_ID) < ids.index("pg_tools")
    assert "writer_app" not in _step(STEP_ID)["if"]
    for step_id in ("scope", "head_verify", "merge_base", "base_control"):
        assert f"steps.{STEP_ID}.outputs.exempt != 'true'" in _step(step_id)["if"]
