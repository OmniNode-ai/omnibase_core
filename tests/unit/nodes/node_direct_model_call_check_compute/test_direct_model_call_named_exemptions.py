# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Named exemptions of check-direct-model-call (OMN-20295).

An exemption names one file, symbol, sink and number of sites. Every test here
plants a case the gate must still refuse, or pins what policy.yaml names.
"""

from __future__ import annotations

import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from omnibase_core.models.nodes.direct_model_call_check import (
    ModelDirectModelCallCheckInput,
    ModelDirectModelCallExemption,
    ModelDirectModelCallFinding,
    ModelDirectModelCallPolicy,
    ModelDirectModelCallSourceFile,
)
from omnibase_core.nodes.node_direct_model_call_check_compute import (
    HandlerDirectModelCallCompute,
)
from omnibase_core.nodes.node_direct_model_call_check_effect.handler import (
    HandlerDirectModelCallCheckEffect,
)
from omnibase_core.nodes.node_direct_model_call_check_effect.runtime_direct_model_call import (
    main,
)
from omnibase_core.validators.no_unguarded_git_subprocess import (
    scrub_git_location_env,
)

pytestmark = pytest.mark.unit

load_policy = HandlerDirectModelCallCheckEffect.load_policy

CLIENT = "src/omnimarket/client.py"
NAMED_TEST = "tests/unit/test_client.py"

CLIENT_SOURCE = """\
import httpx


def ask(url: str) -> None:
    httpx.post(f"{url}/v1/chat/completions", json={"messages": []})
"""

TEST_SOURCE = """\
from omnimarket.client import ask


def test_stubbed() -> None:
    ask("http://127.0.0.1:1")
"""


def _file(path: str, content: str) -> ModelDirectModelCallSourceFile:
    return ModelDirectModelCallSourceFile(path=path, content=content)


def _exemption(**changes: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "path": NAMED_TEST,
        "kind": "call_via",
        "symbol": "test_stubbed",
        "target": f"{CLIENT}::ask",
        "count": 1,
        "reason": "stubbed_test",
    }
    return entry | changes


def _policy(*entries: dict[str, object]) -> ModelDirectModelCallPolicy:
    data = load_policy().model_dump()
    data["exemptions"] = {"omnimarket": list(entries)}
    return ModelDirectModelCallPolicy.model_validate(data)


def _scan(
    policy: ModelDirectModelCallPolicy,
    *files: ModelDirectModelCallSourceFile,
    repo: str = "omnimarket",
) -> tuple[ModelDirectModelCallFinding, ...]:
    return (
        HandlerDirectModelCallCompute()
        .handle(
            ModelDirectModelCallCheckInput(
                policy=policy, repo=repo, files=files, today=date(2027, 1, 1)
            )
        )
        .findings
    )


def _paths(findings: tuple[ModelDirectModelCallFinding, ...]) -> list[str]:
    return sorted(f.path for f in findings)


def test_named_stubbed_test_passes_and_the_product_call_stays_refused() -> None:
    findings = _scan(
        _policy(_exemption()),
        _file(CLIENT, CLIENT_SOURCE),
        _file(NAMED_TEST, TEST_SOURCE),
    )
    assert _paths(findings) == [CLIENT]


def test_a_second_call_in_a_named_symbol_is_refused() -> None:
    grown = TEST_SOURCE + '    ask("http://127.0.0.1:2")\n'
    findings = _scan(
        _policy(_exemption()),
        _file(CLIENT, CLIENT_SOURCE),
        _file(NAMED_TEST, grown),
    )
    assert _paths(findings) == [CLIENT, NAMED_TEST]


def test_another_symbol_in_a_named_file_is_refused() -> None:
    other = TEST_SOURCE + '\n\ndef test_live() -> None:\n    ask("http://h:1")\n'
    findings = _scan(
        _policy(_exemption()),
        _file(CLIENT, CLIENT_SOURCE),
        _file(NAMED_TEST, other),
    )
    assert [f.symbol for f in findings if f.path == NAMED_TEST] == ["test_live"]


def test_a_product_caller_of_a_named_function_is_refused() -> None:
    product = "src/omnimarket/product.py"
    named = _exemption(
        path=CLIENT,
        kind="http",
        symbol="ask",
        target="http",
        reason="delegation",
    )
    findings = _scan(
        _policy(named),
        _file(CLIENT, CLIENT_SOURCE),
        _file(
            product,
            "from omnimarket.client import ask\n\n\ndef run() -> None:\n"
            '    ask("http://h:1")\n',
        ),
    )
    assert _paths(findings) == [product]


def test_an_exemption_applies_to_its_own_repository_only() -> None:
    findings = _scan(
        _policy(_exemption()),
        _file(CLIENT, CLIENT_SOURCE),
        _file(NAMED_TEST, TEST_SOURCE),
        repo="omniclaude",
    )
    assert _paths(findings) == [CLIENT, NAMED_TEST]


@pytest.mark.parametrize(
    "changes",
    [
        {"path": "tests/*"},
        {"path": "tests/unit/"},
        {"path": "src/omnimarket/client.py"},
        {"path": "src/omnimarket/client.py", "reason": "outside_product"},
        {"path": "plugins/onex/x.py", "reason": "outside_product"},
        {"count": 0},
        {"reason": "because"},
        {"reason": "read_only_address"},
        {"reason": "delegation"},
        {"path": "src/omnimarket/tests/test_x.py", "reason": "read_only_address"},
        {"path": "scripts/tests/test-x.sh", "reason": "outside_product"},
    ],
)
def test_a_wide_or_misplaced_exemption_is_invalid(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ModelDirectModelCallExemption.model_validate(_exemption(**changes))


def test_policy_exemptions_are_pinned() -> None:
    """Naming one more site is a reviewed change to policy.yaml and this test."""
    counted = {
        repo: dict(
            sorted(
                Counter(
                    reason
                    for entry in entries
                    for reason in [entry.reason.value] * entry.count
                ).items()
            )
        )
        for repo, entries in load_policy().exemptions.items()
    }
    assert counted == {
        "omnimarket": {
            "outside_product": 5,
            "read_only_address": 2,
            "stubbed_test": 15,
        },
        "omnibase_infra": {
            "delegation": 3,
            "outside_product": 2,
            "read_only_address": 7,
            "stubbed_test": 17,
        },
        "omniclaude": {
            "outside_product": 2,
            "read_only_address": 5,
            "stubbed_test": 2,
        },
    }


def test_planted_product_call_turns_the_cli_red(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The shipped policy, a planted product call: exit 1 and the site is named."""
    planted = tmp_path / "src" / "omnimarket" / "planted.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(CLIENT_SOURCE)
    for args in (("init", "-q"), ("add", "src")):
        subprocess.run(
            ["git", *args], cwd=tmp_path, check=True, env=scrub_git_location_env()
        )
    assert main(["--repo", "omnimarket", "--repo-root", str(tmp_path)]) == 1
    assert "src/omnimarket/planted.py:5" in capsys.readouterr().out


def _login_module(call: str) -> str:
    return (
        f"import subprocess\n\n\ndef check_login(prompt, extra) -> None:\n    {call}\n"
    )


@pytest.mark.unit
def test_the_login_read_with_no_standard_input_passes() -> None:
    source = _login_module(
        'subprocess.run(["codex", "login", "status"], stdin=subprocess.DEVNULL, '
        "capture_output=True, text=True, timeout=30, env=extra)"
    )
    assert _scan(_policy(), _file("scripts/login.py", source)) == ()


@pytest.mark.unit
@pytest.mark.parametrize(
    "call",
    [
        'subprocess.run(["codex", "login", "status", prompt], stdin=subprocess.DEVNULL)',
        'subprocess.run(["codex", "login", "status"], prompt, stdin=subprocess.DEVNULL)',
        'subprocess.run(["codex", "login", "status", "say hi"], stdin=subprocess.DEVNULL)',
        'subprocess.run(["codex", "login", "status", *extra], stdin=subprocess.DEVNULL)',
        'subprocess.run(["codex", "exec", "say hi"], stdin=subprocess.DEVNULL)',
        'subprocess.run(["codex", "login", "status"])',
        'subprocess.run(["codex", "login", "status"], input=prompt)',
        'subprocess.run(["codex", "login", "status"], stdin=subprocess.PIPE)',
        'subprocess.run(["codex", "login", "status"], stdin=open("prompt.txt"))',
        'subprocess.run(["codex", "login", "status"], stdin=subprocess.DEVNULL, **extra)',
        'subprocess.Popen(["codex", "login", "status"], stdin=subprocess.DEVNULL)',
        'subprocess.run(["codex", "login", "status"], stdin=subprocess.DEVNULL); '
        'subprocess.run(["codex", "exec", "say hi"])',
        'subprocess.run(["codex", "login", "status"], stdin=subprocess.DEVNULL, '
        'env=subprocess.run(["codex", "exec", "say hi"]))',
    ],
)
def test_the_login_read_with_a_prompt_file_or_input_is_refused(call: str) -> None:
    findings = _scan(_policy(), _file("scripts/login.py", _login_module(call)))
    assert [f.target for f in findings] == ["codex"]
