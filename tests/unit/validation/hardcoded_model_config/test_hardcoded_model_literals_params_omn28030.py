# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The hard-coded-parameter ratchet refuses a literal parameter in code (OMN-28040, ruling 2026-12-21).

A limit, timeout, retry, interval, batch size, threshold, lease, port, host and similar parameter
lives only as a contract default that the settings store can override. The rule set refuses the
literal wherever it is written: an assignment, a keyword, a parameter default, a ``Field`` default,
a module constant, a TypeScript default or fallback and a generic host.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from omnibase_core.models.private_vocabulary import ModelPrivateVocabularyResolution
from omnibase_core.models.validation.model_hardcoded_literal_rule_set import (
    ModelHardcodedLiteralRuleSet,
)
from omnibase_core.validation.checker_hardcoded_model_literals import (
    check_text,
    load_rule_set,
    scan_literals,
)
from omnibase_core.validation.hardcoded_model_config import (
    runtime_hardcoded_model_config as runtime,
)
from omnibase_core.validation.validator_hardcoded_model_literals import (
    ValidatorHardcodedModelLiterals,
)

_FORMS = runtime.load_policy(
    ModelPrivateVocabularyResolution.model_construct(path=None, text=None)
)
_CONTRACT = ValidatorHardcodedModelLiterals().contract


def _rules() -> ModelHardcodedLiteralRuleSet:
    return load_rule_set(
        list(_CONTRACT.rules),
        github_org="ExampleOrg",
        repository_names=("omnibase_core", "omnimarket"),
        host_names=("h201", "h202"),
        python_suffixes=_FORMS.python_suffixes,
        slash_comment_suffixes=_FORMS.slash_comment_suffixes,
        no_comment_suffixes=_FORMS.no_comment_suffixes,
        exclude_patterns=_CONTRACT.exclude_patterns,
    )


def _families(path: str, text: str) -> list[str]:
    return [hit[1] for hit in scan_literals(path, text + "\n", _rules())]


# Each row is a literal the ruling names that the earlier rule set let through: the known
# failures of 2026-12 (the 45 minute lease, the 0.75 load bar, the swap-in bar, the 8K output
# cap) and the names and forms the inventory found missing.
REFUSED_PYTHON = [
    ("O", "DEFAULT_LEASE_S = 2700"),
    ("O", "DEFAULT_MAX_LOAD_PER_CORE = 0.75"),
    ("O", "SWAP_IN_BOUND_KB_S = 20000.0"),
    ("O", "reply = client.complete(max_tokens=8192)"),
    ("O", "seconds: int = 2700"),
    ("O", "def pump(poll_interval=2.5): ..."),
    ("O", "def pump(*, batch_size=500): ..."),
    ("O", "limit = 100"),
    ("O", "circuit_breaker_threshold = 5"),
    ("O", "worker_count: int = Field(default=4)"),
    ("O", "max_retries: int = Field(default=3, ge=0, le=10)"),
    ("O", "max_retries: int = Field(3, ge=0)"),
    ("O", "cache_ttl_seconds: int = 300"),
    ("O", "server_port: int = 8080"),
    ("O", "_MAX_STRING_LENGTH = 10000"),
    ("O", "_MAX_LIST_ITEMS = 1000"),
    ("B", "OUTPUT_ITEMS_BOUND = 12"),
    ("A", 'BIND = "0.0.0.0"'),
    ("A", 'BASE = "http://localhost:8080/api"'),
    ("A", 'ADDRESS = f"127.0.0.1:8080/{path}"'),
    ("A", 'host = "host.docker.internal"'),
]

# What a contract-driven module writes instead: it reads the value, it never holds one.
PASSED_PYTHON = [
    "limit = settings.limit",
    "def pump(poll_interval): ...",
    "max_retries: int = Field(description='from the contract', ge=0)",
    "max_retries: int = Field(default=None)",
    "retries = 0",
    "offset = -1",
    "name: str = Field(min_length=1, max_length=64)",
    "Name = Annotated[str, StringConstraints(min_length=1)]",
    "# limit = 100",
    "def f():\n    '''limit = 100 on localhost'''\n    return 1",
    "BIND = settings.bind",
]


@pytest.mark.unit
@pytest.mark.parametrize(("family", "text"), REFUSED_PYTHON)
def test_a_new_parameter_literal_is_refused(family: str, text: str) -> None:
    assert _families("src/pkg/mod.py", text) == [family]


@pytest.mark.unit
@pytest.mark.parametrize("text", PASSED_PYTHON)
def test_reading_a_parameter_from_the_contract_passes(text: str) -> None:
    assert _families("src/pkg/mod.py", text) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "text",
    [
        "export const port = process.env.PORT ?? 5173;",
        "const cfg = { timeoutMs: 5000 };",
        "function poll(intervalMs = 2000) { return intervalMs; }",
        "const retries: number = 3;",
    ],
)
def test_a_typescript_default_or_fallback_literal_is_refused(text: str) -> None:
    assert _families("src/web/mod.ts", text) == ["O"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "text",
    [
        "const port = config.port;",
        "if (retries === 3) { stop(); }",
        "// const retries = 3;",
        "let cfg: { timeoutMs: number };",
    ],
)
def test_a_typescript_read_of_the_contract_passes(text: str) -> None:
    assert _families("src/web/mod.ts", text) == []


@pytest.mark.unit
def test_a_value_below_one_is_a_parameter_but_zero_and_the_sentinel_are_not() -> None:
    assert _families("src/pkg/mod.py", "min_confidence = 0.7") == ["O"]
    assert _families("src/pkg/mod.py", "sleep_s = 0.001") == ["O"]
    assert _families("src/pkg/mod.py", "max_retries = 0") == []
    assert _families("src/pkg/mod.py", "max_retries = -1") == []


@pytest.mark.unit
def test_a_line_judged_as_an_operational_number_is_not_also_a_budget() -> None:
    assert _families("src/pkg/mod.py", "GH_CALL_BUDGET = 12") == ["O"]
    assert _families("src/pkg/mod.py", "OUTPUT_ITEMS_BOUND = 12") == ["B"]


@pytest.mark.unit
def test_the_issue_names_the_contract_as_the_only_home_remediation() -> None:
    rules = _rules()
    by_family = {row.family: row for row in rules.rows}
    for family in ("O", "B", "A"):
        remediation = by_family[family].remediation.lower()
        assert "contract" in remediation, family
        assert "settings store" in remediation, family
    assert "policy model field default" not in by_family["B"].remediation
    [issue] = check_text("src/pkg/mod.py", "limit = 100\n", rules)
    assert issue.suggestion is not None
    assert "do not write it, or a default for it, in code" in issue.suggestion


def _write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.mark.unit
def test_the_ratchet_passes_on_its_baseline_and_fails_on_a_new_literal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    existing = "retry_limit = 5\n"
    _write(tmp_path, "src/pkg/a.py", existing)
    baseline = "config/hardcoded_model_config_baseline.yaml"
    _write(tmp_path, baseline, yaml.safe_dump({"schema_version": 1, "entries": []}))
    # An unbaselined literal fails ...
    assert runtime.main(["--baseline", baseline, "src/pkg/a.py"]) == 1
    capsys.readouterr()
    # ... and passes once the baseline holds it, which only a shrink-only edit can undo.
    entry = {
        "path": "src/pkg/a.py",
        "family": "O",
        "content_sha1": hashlib.sha1(
            existing.strip().encode(), usedforsecurity=False
        ).hexdigest(),
    }
    _write(
        tmp_path, baseline, yaml.safe_dump({"schema_version": 1, "entries": [entry]})
    )
    assert runtime.main(["--baseline", baseline, "src/pkg/a.py"]) == 0
    # A second, new literal in the same file fails on top of the baseline.
    _write(tmp_path, "src/pkg/a.py", existing + "poll_interval_s = 0.5\n")
    assert runtime.main(["--baseline", baseline, "src/pkg/a.py"]) == 1
    assert "src/pkg/a.py:2: [O in SOURCE]" in capsys.readouterr().out
