# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Fail-closed gate: the repo declares a single, literal, pinned interpreter
version and every CI workflow agrees with it (OMN-14953).

Root cause (verified statically, OMN-14953 canary finding F3): this repo has
no ``.python-version`` file and ``pyproject.toml`` declares an open-ended
``requires-python = ">=3.12"`` with no upper bound. ``uv`` resolves the
*newest* interpreter satisfying that constraint on each host independently —
3.12 on laptop/CI (where 3.12 happens to be what's installed/pinned), 3.13.12
on the ``.200`` lane venv (which installs ``python@3.13`` per the fleet
bring-up plan). Nothing in the repo asserts these must match; the skew is a
silent per-host floating resolution, not a declared contract.

This gate is the declared contract:

* ``test_python_version_file_pins_a_single_literal_version`` — the repo root
  must carry a ``.python-version`` file containing exactly one literal minor
  version (``X.Y``, no range, no alias like ``3.12-dev`` or ``pypy3.12``).
  FAILS today: the file does not exist.
* ``test_python_version_file_matches_ci_python_version`` — once present, the
  ``.python-version`` literal must equal every ``PYTHON_VERSION:`` declared
  across ``.github/workflows/*.yml`` (guards drift in either direction: a
  future CI bump that forgets the pin file, or a pin-file edit that forgets
  CI).

Both tests are hermetic: pure static file reads, no live ``.200``/network
access, no subprocess interpreter probe.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

_LITERAL_VERSION_RE = re.compile(r"^3\.\d+$")
_WORKFLOW_PYTHON_VERSION_RE = re.compile(
    r"""^\s*PYTHON_VERSION\s*:\s*["']?(?P<version>[^"'\s#]+)["']?\s*(?:#.*)?$""",
    re.MULTILINE,
)


def _python_version_file() -> Path:
    return REPO_ROOT / ".python-version"


def _declared_ci_python_versions() -> dict[str, set[str]]:
    """Map workflow filename -> set of PYTHON_VERSION literals it declares."""
    workflows_dir = REPO_ROOT / ".github" / "workflows"
    found: dict[str, set[str]] = {}
    for workflow_path in sorted(workflows_dir.glob("*.yml")):
        text = workflow_path.read_text(encoding="utf-8")
        versions = set(_WORKFLOW_PYTHON_VERSION_RE.findall(text))
        if versions:
            found[workflow_path.name] = versions
    return found


def test_python_version_file_pins_a_single_literal_version() -> None:
    """The repo must declare exactly one literal interpreter minor version.

    RED today: no ``.python-version`` file exists at the repo root, so
    ``uv`` floats to whatever interpreter is newest-available on the host
    (3.12 on laptop/CI, 3.13.12 observed on the .200 lane venv).
    """
    version_file = _python_version_file()
    assert version_file.is_file(), (
        f"{version_file} does not exist -- the interpreter is unpinned and "
        "uv floats to the newest interpreter satisfying "
        'pyproject.toml\'s open-ended `requires-python = ">=3.12"` on each '
        "host independently (OMN-14953: laptop/CI resolve 3.12, the .200 "
        "lane venv resolved 3.13.12)."
    )

    content = version_file.read_text(encoding="utf-8").strip()
    assert content, f"{version_file} is empty -- must pin a literal version"
    assert _LITERAL_VERSION_RE.match(content), (
        f"{version_file} content {content!r} is not a literal `X.Y` minor "
        "version (no ranges, no alias/dev/pypy qualifiers allowed -- the "
        "pin must be unambiguous across every host that reads it)."
    )


def test_python_version_file_matches_ci_python_version() -> None:
    """The pinned literal must equal every CI-declared PYTHON_VERSION.

    Guards drift in both directions: CI bumping its Python version without
    updating the pin file, or the pin file being edited without updating CI.
    """
    version_file = _python_version_file()
    assert version_file.is_file(), (
        f"{version_file} does not exist -- see "
        "test_python_version_file_pins_a_single_literal_version for the "
        "primary assertion."
    )
    pinned = version_file.read_text(encoding="utf-8").strip()

    declared = _declared_ci_python_versions()
    assert declared, (
        "no .github/workflows/*.yml file declares PYTHON_VERSION -- this "
        "assertion can't be evaluated; re-verify the workflow glob."
    )

    mismatches = {
        workflow: versions
        for workflow, versions in declared.items()
        if versions != {pinned}
    }
    assert not mismatches, (
        f"pinned .python-version={pinned!r} does not match PYTHON_VERSION "
        f"declared in these workflows: {mismatches!r}. The pin file and "
        "every CI workflow must agree on a single literal interpreter "
        "version."
    )
