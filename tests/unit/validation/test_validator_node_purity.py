# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Unit tests for ValidatorNodePurity (OMN-13283)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omnibase_core.enums.enum_node_kind import EnumNodeKind
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.nodes.node_node_purity_check_compute.runtime_node_purity_check import (
    main,
)
from omnibase_core.validation.validator_node_purity import (
    _SUPPRESSION_MARKER,
    EnumNodePurityRule,
    ValidatorNodePurity,
)

pytestmark = pytest.mark.unit


def _write_node(tmp_path: Path, name: str, body: str) -> Path:
    nodes_dir = tmp_path / "src" / "pkg" / "nodes"
    nodes_dir.mkdir(parents=True, exist_ok=True)
    target = nodes_dir / name
    target.write_text(body, encoding="utf-8")
    return target


def _write_non_node(tmp_path: Path, name: str, body: str) -> Path:
    other = tmp_path / "src" / "pkg" / "handlers"
    other.mkdir(parents=True, exist_ok=True)
    target = other / name
    target.write_text(body, encoding="utf-8")
    return target


def test_clean_node_has_no_violations(tmp_path: Path) -> None:
    f = _write_node(
        tmp_path, "node_clean.py", "def compute(x: int) -> int:\n    return x + 1\n"
    )
    assert ValidatorNodePurity().check_file(f) == []


def test_net_client_import_flagged(tmp_path: Path) -> None:
    f = _write_node(tmp_path, "node_bad.py", "import httpx\n")
    violations = ValidatorNodePurity().check_file(f)
    assert len(violations) == 1
    assert violations[0].rule is EnumNodePurityRule.NET_CLIENT


def test_env_getenv_flagged(tmp_path: Path) -> None:
    f = _write_node(tmp_path, "node_bad.py", "import os\n\nx = os.getenv('X')\n")
    violations = ValidatorNodePurity().check_file(f)
    assert any(v.rule is EnumNodePurityRule.ENV_ACCESS for v in violations)


def test_environ_subscript_flagged(tmp_path: Path) -> None:
    f = _write_node(tmp_path, "node_bad.py", "import os\n\nx = os.environ['X']\n")
    violations = ValidatorNodePurity().check_file(f)
    assert any(v.rule is EnumNodePurityRule.ENV_ACCESS for v in violations)


def test_open_call_flagged(tmp_path: Path) -> None:
    f = _write_node(tmp_path, "node_bad.py", "data = open('/etc/passwd').read()\n")
    violations = ValidatorNodePurity().check_file(f)
    assert any(v.rule is EnumNodePurityRule.FILE_IO for v in violations)


def test_pathlib_read_text_flagged(tmp_path: Path) -> None:
    body = (
        "from pathlib import Path\n\nfile_path = Path('a')\nx = file_path.read_text()\n"
    )
    f = _write_node(tmp_path, "node_bad.py", body)
    violations = ValidatorNodePurity().check_file(f)
    assert any(v.rule is EnumNodePurityRule.FILE_IO for v in violations)


def test_non_node_file_is_not_checked(tmp_path: Path) -> None:
    # Same forbidden content, but outside a 'nodes' directory -> not a node, skipped.
    f = _write_non_node(tmp_path, "handler_io.py", "import httpx\n")
    assert ValidatorNodePurity().check_file(f) == []


def test_type_checking_import_allowed(tmp_path: Path) -> None:
    body = "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import httpx\n"
    f = _write_node(tmp_path, "node_tc.py", body)
    assert ValidatorNodePurity().check_file(f) == []


def test_inline_suppression_marker(tmp_path: Path) -> None:
    f = _write_node(
        tmp_path,
        "node_boundary.py",
        "import os\n\nx = os.getenv('X')  # node-purity-ok: bootstrap shim\n",
    )
    assert ValidatorNodePurity().check_file(f) == []


def test_cli_returns_zero_on_clean(tmp_path: Path) -> None:
    f = _write_node(tmp_path, "node_clean.py", "def f() -> int:\n    return 1\n")
    assert main([str(f), "--quiet"]) == 0


def test_cli_returns_one_on_violation(tmp_path: Path) -> None:
    f = _write_node(tmp_path, "node_bad.py", "import asyncpg\n")
    assert main([str(f), "--quiet"]) == 1


_SUBPROCESS = EnumNodePurityRule.SUBPROCESS_CALL
_CLOCK = EnumNodePurityRule.CLOCK_READ
_SPAWN = "import subprocess\n\nsubprocess.run(['true'])\n"
_CLOCKS = (
    "import time\nfrom datetime import UTC, datetime\n\n"
    "a = time.time()\nb = datetime.now(UTC)\n"
)


def _write_kind_node(
    tmp_path: Path, contract: str | None, body: str, name: str = "handler.py"
) -> Path:
    node_dir = tmp_path / "src" / "pkg" / "nodes" / "node_x"
    node_dir.mkdir(parents=True, exist_ok=True)
    if contract is not None:
        (node_dir / "contract.yaml").write_text(contract, encoding="utf-8")
    target = node_dir / "handlers" / name
    target.parent.mkdir(exist_ok=True)
    target.write_text(body, encoding="utf-8")
    return target


def _found(path: Path) -> list[tuple[int, EnumNodePurityRule]]:
    return [(v.line, v.rule) for v in ValidatorNodePurity().check_file(path)]


@pytest.mark.parametrize(
    "contract",
    [
        "node_type: compute\n",
        "node_type: reducer\n",
        "node_type: COMPUTE_GENERIC\n",
        "node_type: REDUCER_GENERIC\n",
        "descriptor:\n  node_archetype: reducer\n",
    ],
)
def test_subprocess_and_clock_reported_in_pure_kinds(
    tmp_path: Path, contract: str
) -> None:
    spawn = _write_kind_node(tmp_path, contract, _SPAWN, "handler_spawn.py")
    clocks = _write_kind_node(tmp_path, contract, _CLOCKS, "handler_clock.py")
    assert _found(spawn) == [(3, _SUBPROCESS)]
    assert _found(clocks) == [(4, _CLOCK), (5, _CLOCK)]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("from time import time\n\ntime()\n", [(3, _CLOCK)]),
        ("import subprocess as sp\n\nsp.run(['true'])\n", [(3, _SUBPROCESS)]),
        ("from subprocess import run\n\nrun(['true'])\n", [(3, _SUBPROCESS)]),
        ("from datetime import datetime\n\ndatetime.now()\n", [(3, _CLOCK)]),
        ("import os\n\nos.system('true')\n", [(3, _SUBPROCESS)]),
        ("from .time import time\n\ntime()\n", []),
    ],
)
def test_subprocess_and_clock_resolve_aliases(
    tmp_path: Path, body: str, expected: list[tuple[int, EnumNodePurityRule]]
) -> None:
    assert _found(_write_kind_node(tmp_path, "node_type: compute\n", body)) == expected


@pytest.mark.parametrize(
    "contract",
    [
        "node_type: effect\n",
        "node_type: orchestrator\n",
        "node_type: ORCHESTRATOR_GENERIC\n",
        None,
        "name: x\n",
        "node_type: compute\ndescriptor:\n  node_archetype: effect\n",
    ],
)
def test_subprocess_and_clock_silent_for_other_kinds(
    tmp_path: Path, contract: str | None
) -> None:
    assert _found(_write_kind_node(tmp_path, contract, _SPAWN + _CLOCKS)) == []


@pytest.mark.parametrize(
    "contract",
    [b"node_type: [unclosed\n", b"- not a mapping\n", b"\xff\xfe\n"],
)
def test_subprocess_and_clock_unreadable_contract_names_the_file(
    tmp_path: Path, contract: bytes
) -> None:
    handler = _write_kind_node(tmp_path, "", _SPAWN)
    path = tmp_path / "src" / "pkg" / "nodes" / "node_x" / "contract.yaml"
    path.write_bytes(contract)
    with pytest.raises(ModelOnexError) as raised:
        ValidatorNodePurity().check_file(handler)
    assert str(path.resolve()) in raised.value.message


def test_subprocess_and_clock_need_a_declared_kind_in_check_source() -> None:
    validator = ValidatorNodePurity()
    path = Path("src/pkg/nodes/node_x/handler.py")
    assert validator.check_source(path, _SPAWN) == []
    found = validator.check_source(path, _SPAWN, declared_kind=EnumNodeKind.COMPUTE)
    assert [v.rule for v in found] == [_SUBPROCESS]


def test_subprocess_and_clock_line_marker_suppresses(tmp_path: Path) -> None:
    body = f"import time\n\ntime.time()  # {_SUPPRESSION_MARKER}: boundary\n"
    assert _found(_write_kind_node(tmp_path, "node_type: compute\n", body)) == []


def test_subprocess_and_clock_command_exits_one(tmp_path: Path) -> None:
    f = _write_kind_node(tmp_path, "node_type: compute\n", _SPAWN)
    assert main([str(f), "--quiet"]) == 1
