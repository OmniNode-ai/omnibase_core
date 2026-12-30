# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Shared harness of the text-cut and written-count tests (OMN-28658).

Every helper drives the packaged policy, the packaged rule rows and the real
handler, or the real command line over a throwaway git repository.
"""

from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

from omnibase_core.models.private_vocabulary import ModelPrivateVocabularyResolution
from omnibase_core.validation.hardcoded_model_config import (
    runtime_hardcoded_model_config as runtime,
)
from omnibase_core.validation.hardcoded_model_config.handler import (
    HandlerHardcodedModelConfigCompute,
    compare_with_baseline,
)
from omnibase_core.validation.hardcoded_model_config.models import (
    ModelHardcodedModelConfigBaselineEntry,
    ModelHardcodedModelConfigFinding,
    ModelHardcodedModelConfigScanInput,
)

SOURCE_PATH = "src/pkg/a.py"
BASELINE_PATH = "config/hardcoded_model_config_baseline.yaml"
_NEUTRAL = ModelPrivateVocabularyResolution.model_construct(path=None, text=None)


@lru_cache(maxsize=1)
def handler() -> HandlerHardcodedModelConfigCompute:
    policy = runtime.load_policy(_NEUTRAL)
    return HandlerHardcodedModelConfigCompute(
        policy, runtime.load_literal_rule_set(policy)
    )


def findings(
    text: str, path: str = SOURCE_PATH
) -> list[ModelHardcodedModelConfigFinding]:
    result = handler().handle(
        ModelHardcodedModelConfigScanInput(path=path, content=text)
    )
    return list(result.findings)


def places(text: str, path: str = SOURCE_PATH) -> list[tuple[int, str]]:
    """The (line, family) of every finding, one per finding."""
    return [(f.line, f.family) for f in findings(text, path)]


def refused(before: str, after: str, path: str = SOURCE_PATH) -> list[tuple[int, str]]:
    """The findings of ``after`` that the list written from ``before`` does not cover."""
    listed = [
        ModelHardcodedModelConfigBaselineEntry(
            path=f.path, family=f.family, content_sha1=f.content_sha1
        )
        for f in findings(before, path)
    ]
    new, _stale = compare_with_baseline(
        findings(after, path), listed, frozenset({path}), frozenset()
    )
    return [(f.line, f.family) for f in new]


def write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def git(root: Path, *args: str) -> None:
    # A whole environment of its own: no GIT_* name of a hook can reach this repo.
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=root,
        env={
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "HOME": str(root),
            "PATH": "/usr/local/bin:/usr/bin:/bin",
        },
        check=True,
        capture_output=True,
    )


def stage_all(root: Path) -> None:
    if not (root / ".git").exists():
        git(root, "init", "-q")
    git(root, "add", "-A")


def commit_all(root: Path) -> None:
    stage_all(root)
    git(root, "commit", "-q", "-m", "state")


def write_list(root: Path) -> None:
    """Write the list with the check's own command."""
    stage_all(root)
    assert runtime.main(["--all", "--baseline", BASELINE_PATH, "--write-baseline"]) == 0
    git(root, "add", "-A")


def check_all(base: str | None = None) -> int:
    argv = ["--all", "--baseline", BASELINE_PATH]
    if base:
        argv += ["--base", base]
    return runtime.main(argv)
