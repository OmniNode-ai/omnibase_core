# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The most repeated hard-coded parameters are contract defaults the store can override (OMN-28041).

A parameter lives only as a default of ``contracts/parameter_defaults.yaml``; the settings store
overrides it through the ``${env.NAME:default}`` reference, and code reads it and never holds a
default of its own.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.configuration.model_contract_parameter_defaults import (
    contract_parameter_int,
)

SRC = Path(__file__).parents[4] / "src/omnibase_core"

# parameter -> (name as code wrote it, value the code held, env name the store sets)
MOVED = {
    "max_string_length": ("_MAX_STRING_LENGTH", 10000, "ONEX_PARAM_MAX_STRING_LENGTH"),
    "max_list_items": ("_MAX_LIST_ITEMS", 1000, "ONEX_PARAM_MAX_LIST_ITEMS"),
    "max_retries": ("max_retries", 3, "ONEX_PARAM_MAX_RETRIES"),
    "timeout_seconds": ("timeout_seconds", 30, "ONEX_PARAM_TIMEOUT_SECONDS"),
    "buffer_size": ("buffer_size", 100, "ONEX_PARAM_BUFFER_SIZE"),
    "failure_threshold": ("failure_threshold", 5, "ONEX_PARAM_FAILURE_THRESHOLD"),
    "timeout_ms": ("timeout_ms", 30000, "ONEX_PARAM_TIMEOUT_MS"),
    "cache_ttl_seconds": ("cache_ttl_seconds", 300, "ONEX_PARAM_CACHE_TTL_SECONDS"),
}


@pytest.mark.unit
@pytest.mark.parametrize(("parameter", "moved"), MOVED.items())
def test_the_contract_default_is_the_value_the_code_held(
    parameter: str, moved: tuple[str, int, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, held, env = moved
    monkeypatch.delenv(env, raising=False)
    assert contract_parameter_int(parameter) == held


@pytest.mark.unit
@pytest.mark.parametrize(("parameter", "moved"), MOVED.items())
def test_the_settings_store_overrides_the_contract_default(
    parameter: str, moved: tuple[str, int, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, held, env = moved
    monkeypatch.setenv(env, str(held + 7))
    assert contract_parameter_int(parameter) == held + 7


@pytest.mark.unit
def test_an_unknown_parameter_and_a_non_number_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ModelOnexError):
        contract_parameter_int("never_declared")
    monkeypatch.setenv("ONEX_PARAM_MAX_RETRIES", "three")
    with pytest.raises(ModelOnexError):
        contract_parameter_int("max_retries")


@pytest.mark.unit
def test_a_model_default_follows_the_store_override() -> None:
    probe = (
        "from omnibase_core.models.configuration.model_rest_api_connection_config import "
        "ModelRestApiConnectionConfig\n"
        "from omnibase_core.models.governance.model_day_close_pr import ModelDayClosePR\n"
        "print(ModelRestApiConnectionConfig.model_fields['max_retries'].default)\n"
        "print(ModelDayClosePR.model_fields['title'].metadata[0].max_length)\n"
    )
    env = {"PATH": "/usr/bin:/bin", "ONEX_PARAM_MAX_RETRIES": "9"}
    overridden = subprocess.run(
        [sys.executable, "-c", probe],
        env={**env, "ONEX_PARAM_MAX_STRING_LENGTH": "77"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert overridden.returncode == 0, overridden.stderr
    assert overridden.stdout.split() == ["9", "77"]
    default = subprocess.run(
        [sys.executable, "-c", probe],
        env={"PATH": env["PATH"]},
        capture_output=True,
        text=True,
        check=False,
    )
    assert default.returncode == 0, default.stderr
    assert default.stdout.split() == ["3", "10000"]


# Files that still hold a literal default for a declared parameter. Moving them is blocked until the
# pydantic extra="forbid" baseline (the models) or the canonical-file-shape baseline (the factories,
# the mixin and the sink) lets a modified file keep its shape; this set may only shrink.
STILL_HELD = frozenset(
    {
        "src/omnibase_core/factories/profiles/factory_profile_effect.py",
        "src/omnibase_core/factories/profiles/factory_profile_orchestrator.py",
        "src/omnibase_core/mixins/mixin_introspection_publisher.py",
        "src/omnibase_core/models/cli/model_cli_advanced_params.py",
        "src/omnibase_core/models/configuration/model_request_retry_config.py",
        "src/omnibase_core/models/contracts/model_event_coordination_config.py",
        "src/omnibase_core/models/contracts/model_io_operation_config.py",
        "src/omnibase_core/models/contracts/model_transaction_config.py",
        "src/omnibase_core/models/contracts/subcontracts/model_aggregation_subcontract.py",
        "src/omnibase_core/models/contracts/subcontracts/model_circuit_breaker_subcontract.py",
        "src/omnibase_core/models/contracts/subcontracts/model_event_handling_subcontract.py",
        "src/omnibase_core/models/contracts/subcontracts/model_introspection_subcontract.py",
        "src/omnibase_core/models/contracts/subcontracts/model_retry_subcontract.py",
        "src/omnibase_core/models/contracts/subcontracts/model_route_definition.py",
        "src/omnibase_core/models/contracts/subcontracts/model_state_management_subcontract.py",
        "src/omnibase_core/models/core/model_environment.py",
        "src/omnibase_core/models/discovery/model_discovery_config.py",
        "src/omnibase_core/models/effect/model_effect_input.py",
        "src/omnibase_core/models/examples/model_fallback_strategy.py",
        "src/omnibase_core/models/examples/model_performance_config.py",
        "src/omnibase_core/models/services/model_retry_strategy.py",
        "src/omnibase_core/services/sinks/service_sink_file.py",
    }
)


def _number(node: ast.AST | None) -> int | None:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    return None


def _literal_holders(tree: ast.Module) -> list[tuple[int, str]]:
    held = {name: value for name, value, _ in MOVED.values()}
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if (
                isinstance(value, ast.Call)
                and getattr(value.func, "id", getattr(value.func, "attr", ""))
                == "Field"
            ):
                value = next(
                    (kw.value for kw in value.keywords if kw.arg == "default"),
                    value.args[0] if value.args else None,
                )
            for target in targets:
                name = (
                    target.id
                    if isinstance(target, ast.Name)
                    else getattr(target, "attr", "")
                )
                if _number(value) is not None and held.get(name) == _number(value):
                    hits.append((node.lineno, f"{name} = {_number(value)}"))
        elif isinstance(node, ast.Call):
            hits.extend(
                (kw.value.lineno, f"{kw.arg}={_number(kw.value)}")
                for kw in node.keywords
                if kw.arg in held and held[kw.arg] == _number(kw.value)
            )
        elif isinstance(node, ast.arguments):
            positional = [*node.posonlyargs, *node.args]
            pairs = list(
                zip(
                    positional[len(positional) - len(node.defaults) :],
                    node.defaults,
                    strict=True,
                )
            )
            pairs += [
                (a, d)
                for a, d in zip(node.kwonlyargs, node.kw_defaults, strict=True)
                if d is not None
            ]
            hits.extend(
                (d.lineno, f"{a.arg}={_number(d)}")
                for a, d in pairs
                if a.arg in held and held[a.arg] == _number(d)
            )
    return hits


@pytest.mark.unit
def test_no_module_holds_a_literal_default_for_a_parameter_the_contract_declares() -> (
    None
):
    holders: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if not any(name in text for name, _, _ in MOVED.values()):
            continue
        rel = path.relative_to(SRC.parents[1]).as_posix()
        for line, what in _literal_holders(ast.parse(text)):
            holders.setdefault(rel, []).append(f"{line}: {what}")
    assert set(holders) <= STILL_HELD, sorted(set(holders) - STILL_HELD)
    # a file that moved leaves the set: the set only shrinks
    assert set(holders) >= STILL_HELD, sorted(STILL_HELD - set(holders))
