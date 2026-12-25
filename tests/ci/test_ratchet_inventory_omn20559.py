# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Ratchet inventory and retired baselines (OMN-20559).

Every remaining ratchet baseline has a recorded reason, and each retired
ratchet is a plain blocking check: its baseline file is gone, its hook passes
no baseline, and a planted violation fails it with no baseline argument.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from omnibase_core.validation.validator_base import ValidatorBase
from omnibase_core.validation.validator_fixed_tmp_atomic_write import (
    ValidatorFixedTmpAtomicWrite,
)
from omnibase_core.validation.validator_import_none_fallback import (
    ValidatorImportNoneFallback,
)
from omnibase_core.validation.validator_protocol_binding import (
    ValidatorProtocolBinding,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
INVENTORY = REPO_ROOT / "config/ratchet_inventory.yaml"

# where a ratchet baseline, allowlist or waiver list lives in this repository
BASELINE_GLOBS = (
    ".onex_ratchets/*",
    ".secrets.baseline",
    ".yaml-validation-allowlist.yaml",
    "architecture-handshakes/*baseline.yaml",
    "config/*baseline*.yaml",
    "config/*ratchet.yaml",
    "src/omnibase_core/validation/baselines/*.json",
    "src/omnibase_core/validators/*allowlist.yaml",
    "src/omnibase_core/validators/*baseline.yaml",
    "src/omnibase_core/validators/*waivers.yaml",
)

# hook id -> (validator, retired baseline file, a source that violates the rule)
RETIRED: dict[str, tuple[type[ValidatorBase], str, str]] = {
    "no-fixed-tmp-atomic-write": (
        ValidatorFixedTmpAtomicWrite,
        ".onex_ratchets/fixed_tmp_atomic_write_baseline.yaml",
        "def save(path, text):\n"
        '    tmp = path.with_suffix(".tmp")\n'
        "    tmp.write_text(text)\n"
        "    tmp.replace(path)\n",
    ),
    "no-import-none-fallback": (
        ValidatorImportNoneFallback,
        ".onex_ratchets/import_none_fallback_baseline.yaml",
        "try:\n    import missing\nexcept ImportError:\n    missing = None\n",
    ),
    "check-protocol-binding": (
        ValidatorProtocolBinding,
        ".onex_ratchets/protocol_binding_baseline.txt",
        "bus = EventBusInmemory()\n",
    ),
}

pytestmark = pytest.mark.unit


def _inventory() -> dict[str, str]:
    rows = yaml.safe_load(INVENTORY.read_text(encoding="utf-8"))["baselines"]
    paths = [row["path"] for row in rows]
    assert len(paths) == len(set(paths))
    return {row["path"]: row["reason"] for row in rows}


def test_every_remaining_baseline_has_a_recorded_reason() -> None:
    present = {
        path.relative_to(REPO_ROOT).as_posix()
        for pattern in BASELINE_GLOBS
        for path in REPO_ROOT.glob(pattern)
        if path.is_file()
    }
    inventory = _inventory()
    assert present - set(inventory) == set(), "baseline with no recorded reason"
    assert set(inventory) - present == set(), "inventory row for a missing file"
    assert all(reason.strip() for reason in inventory.values())


@pytest.mark.parametrize("hook_id", sorted(RETIRED))
def test_retired_ratchet_is_a_plain_check(hook_id: str) -> None:
    _, baseline, _ = RETIRED[hook_id]
    config = yaml.safe_load(
        (REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    )
    hooks = [h for repo in config["repos"] for h in repo["hooks"] if h["id"] == hook_id]

    assert len(hooks) == 1
    assert "--baseline" not in f"{hooks[0]['entry']} {hooks[0].get('args', [])}"
    assert not (REPO_ROOT / baseline).exists()


@pytest.mark.parametrize("hook_id", sorted(RETIRED))
def test_planted_violation_fails_with_no_baseline_argument(
    hook_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    validator_class, _, source = RETIRED[hook_id]
    target = tmp_path / "src" / "pkg" / "planted.py"
    target.parent.mkdir(parents=True)
    target.write_text(source, encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    result = validator_class().validate([target])

    assert result.issues, hook_id
    assert not result.is_valid
