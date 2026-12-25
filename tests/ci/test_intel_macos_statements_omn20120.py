# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-20120: what omnibase_core and the install canary say about Intel macOS.

AC4: the comment directly above the cryptography pin in pyproject.toml records the
floor's platform consequence: it names macOS x86_64 and says it is not supported.

AC3: the install canary (omnimarket dev) has an Intel macOS leg, or the public
Supported Platforms guide (knowledge_base main) says Intel macOS is not supported.
Both files live in other public repositories, so the live read is not a pytest test:
the local Done gate runs this file as a script, which exits 0 when the two agree,
1 when they do not, and 2 (not run) when a file cannot be read. Under pytest, the
verdict is checked on known cases without the network.
"""

from __future__ import annotations

import http.client
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"
RAW_HOST = "raw.githubusercontent.com"
CANARY_PATH = "/OmniNode-ai/omnimarket/dev/.github/workflows/install-canary-nightly.yml"
GUIDE_PATH = "/OmniNode-ai/knowledge_base/main/guides/supported-platforms.md"


def pin_comment(text: str) -> tuple[int, str]:
    """The cryptography pin's 1-based line and the comment block directly above it."""
    lines = text.splitlines()
    pins = [
        i for i, line in enumerate(lines) if line.strip().startswith('"cryptography>=')
    ]
    assert len(pins) == 1, (
        f"expected one cryptography pin in pyproject.toml, found {len(pins)}"
    )
    block: list[str] = []
    at = pins[0] - 1
    while at >= 0 and lines[at].strip().startswith("#"):
        block.insert(0, lines[at].strip().lstrip("#").strip())
        at -= 1
    return pins[0] + 1, " ".join(block)


def _labels(job: dict[str, Any]) -> list[str]:
    """A job's runner labels: its matrix os values, matrix include os values, and a plain runs-on."""
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    values = matrix.get("os") or []
    labels = [values] if isinstance(values, str) else list(values)
    labels += [
        row.get("os") for row in matrix.get("include") or [] if isinstance(row, dict)
    ]
    runs_on = job.get("runs-on")
    if isinstance(runs_on, str) and "${{" not in runs_on:
        labels.append(runs_on)
    return [str(label) for label in labels if label]


def intel_legs(workflow: dict[str, Any]) -> list[str]:
    """The workflow's runner labels that are Intel macOS."""
    return [
        name
        for job in (workflow.get("jobs") or {}).values()
        for name in _labels(job or {})
        if name.startswith("macos")
        and (name.startswith("macos-13") or "intel" in name or name.endswith("-large"))
    ]


def intel_rows(guide: str) -> list[str]:
    """The guide's table rows whose first cell names Intel macOS."""
    rows: list[str] = []
    for line in guide.splitlines():
        if line.lstrip().startswith("|"):
            first = line.strip().strip("|").split("|")[0].lower()
            if "macos" in first and "intel" in first:
                rows.append(line.strip())
    return rows


def coverage_agrees(canary: str, guide: str) -> tuple[bool, str]:
    """AC3: an Intel macOS leg in the canary, or a guide that says it is not supported."""
    legs = intel_legs(yaml.safe_load(canary) or {})
    rows = intel_rows(guide)
    if not rows:
        return False, "the Supported Platforms guide has no Intel macOS row"
    if legs:
        return True, f"the canary has an Intel macOS leg: {', '.join(legs)}"
    if all("not supported" in row.lower() for row in rows):
        return True, (
            "the canary has no Intel macOS leg, and the guide says Intel macOS "
            "is not supported"
        )
    return False, (
        "the canary has no Intel macOS leg, but the guide does not say Intel macOS "
        "is not supported: " + " / ".join(rows)
    )


def test_pin_comment_names_the_intel_consequence() -> None:
    line, comment = pin_comment(PYPROJECT.read_text(encoding="utf-8"))
    low = comment.lower()
    assert "macos x86_64" in low, (
        f"the comment above the cryptography pin (line {line}) does not name macOS x86_64"
    )
    assert "not supported" in low, (
        f"the comment above the cryptography pin (line {line}) does not say "
        "Intel macOS is not supported"
    )


GUIDE_HEAD = "| Platform | How it installs | Prebuilt wheels |\n|---|---|---|\n"
BUILT_FROM_SOURCE = GUIDE_HEAD + "| macOS on Intel | Built from source | No |\n"
NOT_SUPPORTED = (
    GUIDE_HEAD
    + "| macOS on Intel | **Not supported yet**: run the Linux install inside a "
    "container | No |\n"
)
NO_INTEL_ROW = GUIDE_HEAD + "| Linux on x86_64 | Prebuilt packages | Yes |\n"


def _canary(*labels: str) -> str:
    return yaml.safe_dump(
        {"jobs": {"install": {"strategy": {"matrix": {"os": list(labels)}}}}}
    )


@pytest.mark.parametrize(
    ("canary", "guide", "agrees"),
    [
        (
            _canary("ubuntu-latest", "macos-latest", "macos-15-intel"),
            BUILT_FROM_SOURCE,
            True,
        ),
        (_canary("ubuntu-latest", "macos-latest"), BUILT_FROM_SOURCE, False),
        (_canary("ubuntu-latest", "macos-latest"), NOT_SUPPORTED, True),
        (_canary("ubuntu-latest", "macos-latest"), NO_INTEL_ROW, False),
    ],
    ids=[
        "intel-leg",
        "arm64-only-with-from-source-row",
        "arm64-only-with-not-supported-row",
        "arm64-only-with-no-intel-row",
    ],
)
def test_coverage_verdict_on_known_cases(canary: str, guide: str, agrees: bool) -> None:
    assert coverage_agrees(canary, guide)[0] is agrees


class ReadError(Exception):
    """A public file that could not be read, so the live check did not run."""


def _read(path: str) -> str:
    """One public file's text over HTTPS; ReadError when it cannot be read."""
    where = f"https://{RAW_HOST}{path}"
    connection = http.client.HTTPSConnection(RAW_HOST, timeout=30)
    try:
        connection.request("GET", path)
        reply = connection.getresponse()
        status, reason, body = reply.status, reply.reason, reply.read()
    except (OSError, http.client.HTTPException) as exc:
        msg = f"could not read {where}: {exc}"
        raise ReadError(msg) from exc
    finally:
        connection.close()
    if status != 200:
        msg = f"could not read {where}: HTTP {status} {reason}"
        raise ReadError(msg)
    return body.decode("utf-8")


def main() -> int:
    """AC3's live read: 0 when the canary and the guide agree, 1 when not, 2 when not run."""
    try:
        canary, guide = _read(CANARY_PATH), _read(GUIDE_PATH)
    except ReadError as exc:
        sys.stderr.write(f"NOT RUN: {exc}\n")
        return 2
    agrees, reason = coverage_agrees(canary, guide)
    (sys.stdout if agrees else sys.stderr).write(f"{reason}\n")
    return 0 if agrees else 1


if __name__ == "__main__":
    sys.exit(main())
