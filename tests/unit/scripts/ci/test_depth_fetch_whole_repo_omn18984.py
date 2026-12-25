# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""A script that fetches a missing ref never marks a whole repository shallow (OMN-18984).

A fetch with a depth limit typed in any worktree marks the whole shared repository
shallow, and every other worktree of it then has no merge base with its base branch.
A checkout that is already shallow (a CI runner's) still resolves the ref.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.unit

_SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"


def _load(relative: str) -> ModuleType:
    name = f"depth_fetch_{Path(relative).stem}"
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / relative)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _git(cwd: Path, *args: str) -> str:
    identity = (
        "user.name=t",
        "user.email=t@example.invalid",
        "commit.gpgsign=false",
        f"core.hooksPath={os.devnull}",
    )
    options = [part for setting in identity for part in ("-c", setting)]
    done = subprocess.run(
        ["git", *options, "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
        # A full replacement environment: no inherited GIT_DIR can retarget the call.
        env={"PATH": os.defpath, "GIT_CONFIG_GLOBAL": os.devnull},
    )
    return done.stdout.strip()


def _commit(origin: Path, text: str) -> None:
    (origin / "a.py").write_text(f"X = {text!r}\n", encoding="utf-8")
    _git(origin, "add", "-A")
    _git(origin, "commit", "--quiet", "-m", text)


def _origin_and_clone(tmp_path: Path, *clone_args: str) -> tuple[Path, Path]:
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "--quiet", "--initial-branch=dev")
    for text in ("1", "2", "3"):
        _commit(origin, text)
    checkout = tmp_path / "checkout"
    _git(tmp_path, "clone", "--quiet", *clone_args, f"file://{origin}", str(checkout))
    _git(origin, "checkout", "--quiet", "-b", "side")
    _commit(origin, "4")
    _commit(origin, "5")
    return origin, checkout


def _parity(origin: Path) -> tuple[Callable[[str, Path], bool], str]:
    subject = _load("ci/parity_replay.py")
    return (
        lambda ref, repo: bool(subject._ensure_ref(repo, ref)),
        _git(origin, "rev-parse", "side"),
    )


def _semantic(origin: Path) -> tuple[Callable[[str, Path], bool], str]:
    subject = _load("analysis/semantic_diff.py")
    return (
        lambda ref, repo: bool(subject._ensure_ref_available(ref, repo)),
        "origin/side",
    )


@pytest.mark.parametrize("subject", [_parity, _semantic])
def test_a_whole_repository_stays_whole(
    tmp_path: Path,
    subject: Callable[[Path], tuple[Callable[[str, Path], bool], str]],
) -> None:
    origin, checkout = _origin_and_clone(tmp_path)
    ensure, ref = subject(origin)

    assert ensure(ref, checkout)
    assert _git(checkout, "rev-parse", "--is-shallow-repository") == "false"


@pytest.mark.parametrize("subject", [_parity, _semantic])
def test_a_shallow_checkout_still_resolves_the_ref(
    tmp_path: Path,
    subject: Callable[[Path], tuple[Callable[[str, Path], bool], str]],
) -> None:
    origin, checkout = _origin_and_clone(tmp_path, "--depth=1", "--no-single-branch")
    ensure, ref = subject(origin)

    assert ensure(ref, checkout)
    assert _git(checkout, "show", f"{ref}:a.py") == "X = '5'"
