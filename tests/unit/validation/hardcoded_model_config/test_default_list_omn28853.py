# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The one list takes the old finds once and refuses what changes (OMN-28853 AC3)."""

from __future__ import annotations

import pytest
import yaml

from .cut_support import (
    BASELINE_PATH,
    check_all,
    commit_all,
    findings,
    write,
    write_list,
)

pytestmark = pytest.mark.unit

OLD_FIND = (
    "DEFAULT_TIMEOUT_S = 60.0\n"
    "\n"
    "\n"
    "class Model:\n"
    "    timeout_s: float = DEFAULT_TIMEOUT_S\n"
)
NEW_FIND = 'parser.add_argument("--page-size", type=int, default=1)\n'


def _entries(root) -> list[dict]:
    text = (root / BASELINE_PATH).read_text(encoding="utf-8")
    return yaml.safe_load(text)["entries"]


def test_list_takes_old_finds_once_with_kind_path_key_unit_fingerprint(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    write(root, "src/pkg/a.py", OLD_FIND)
    write_list(root)
    entries = _entries(root)
    # Once: exactly the findings of the scan, one entry per finding.
    assert len(entries) == len(findings(OLD_FIND, "src/pkg/a.py"))
    keyed = [entry for entry in entries if entry["place_key"]]
    assert keyed, "no entry carries the tree place key"
    for entry in keyed:
        assert entry["family"] == "O"  # the kind
        assert entry["path"] == "src/pkg/a.py"  # the stable path
        assert entry["unit"] == "time"  # the unit the name names
        assert entry["value_sha1"]  # the fingerprint of the value


def test_list_takes_old_finds_once_refuses_a_changed_value(tmp_path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    write(root, "src/pkg/a.py", OLD_FIND)
    write_list(root)
    write(root, "src/pkg/a.py", OLD_FIND.replace("60.0", "90.0"))
    commit_all(root)
    assert check_all() == 1


def test_list_takes_old_finds_once_refuses_a_new_entry(tmp_path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    write(root, "src/pkg/a.py", OLD_FIND)
    write_list(root)
    write(root, "src/pkg/b.py", NEW_FIND)
    commit_all(root)
    assert check_all() == 1


def test_list_takes_old_finds_once_no_second_list_is_read(tmp_path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    write(root, "src/pkg/a.py", OLD_FIND)
    write_list(root)
    write(root, "src/pkg/a.py", OLD_FIND.replace("60.0", "90.0"))
    # A second file that holds exactly the changed value's entries: it is not
    # the one list the check reads, so the change stays refused.
    from omnibase_core.validation.hardcoded_model_config import (
        runtime_hardcoded_model_config as runtime,
    )

    assert runtime.main(["--all", "--baseline", "config/second_list.yaml", "--write-baseline"]) == 0
    commit_all(root)
    assert check_all() == 1


def test_list_takes_old_finds_once_old_find_growth_at_base_is_admitted(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    write(root, "src/pkg/a.py", OLD_FIND)
    commit_all(root)
    base = "HEAD"
    write_list(root)
    commit_all(root)
    assert check_all(base) == 0
