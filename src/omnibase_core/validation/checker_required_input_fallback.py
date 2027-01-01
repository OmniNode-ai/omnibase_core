# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Pure checker for ``required_input_fallback`` (OMN-24538, fail-open ratchets).

A node whose contract declares an input ``required`` must not answer that input's absence with a
made-up value: a ``get`` with a default (positional or by keyword), a three-argument ``getattr``, an
``or`` over a literal, a conditional that falls back to a literal when the input is missing, or an
``except`` whose body returns a literal all let the handler carry on as if the input had arrived.
A made-up value is a constant, an empty container, an empty ``list``/``dict``/``set``/``tuple``/
``str``/``frozenset`` call, or a negated number. Facts in (one module's path and source, plus the input names the node's contract marks
required), ``ModelValidationIssue`` out. The contract file name, the ``get`` and ``getattr``
method names, the annotation marker and the reason and remediation texts are ``parameters`` of the
``required_input_fallback`` rule row of ``contracts/required_input_fallback.validation.yaml``; an
enabled row with a missing or mistyped parameter raises, so a broken contract fails to load
instead of passing every file. No file read, no clock, no environment; a module that does not
parse, or a contract text that does not parse as a mapping, raises instead of being judged clean.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping
from pathlib import Path

import yaml

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.common.model_validation_issue import ModelValidationIssue
from omnibase_core.models.contracts.subcontracts.model_validator_rule import (
    ModelValidatorRule,
)
from omnibase_core.utils.util_safe_yaml_loader import load_yaml_mapping_no_duplicates
from omnibase_core.validation.checker_detector_common import (
    detector_issue,
    is_annotated,
)
from omnibase_core.validation.checker_rule_parameters import rule_string, rule_strings

RULE_REQUIRED_INPUT_FALLBACK = "required_input_fallback"

_INPUTS_KEY = "inputs"
_REQUIRED_KEY = "required"


def required_inputs(contract_text: str) -> tuple[str, ...]:
    """The input names ``contract_text`` marks ``required: true`` (a boolean; the string is not).

    Every ``inputs`` mapping in the contract counts, so a flow nested under a step declares too.
    Text that does not parse, or that parses to something other than a mapping, raises: a damaged
    contract must stop the validator instead of passing every handler clean.
    """
    try:
        loaded = load_yaml_mapping_no_duplicates(
            contract_text, source=RULE_REQUIRED_INPUT_FALLBACK
        )
    except (yaml.YAMLError, ValueError) as exc:
        raise ModelOnexError(
            message=(
                f"{RULE_REQUIRED_INPUT_FALLBACK}: the node contract does not parse as a "
                f"mapping: {exc}"
            ),
            error_code=EnumCoreErrorCode.VALIDATION_ERROR,
        ) from exc
    return tuple(dict.fromkeys(_collect(loaded)))


def _collect(node: object) -> Iterator[str]:
    """Yield the ``required: true`` entry names of every ``inputs`` mapping under ``node``."""
    if isinstance(node, Mapping):
        inputs = node.get(_INPUTS_KEY)
        if isinstance(inputs, Mapping):
            yield from (
                str(name)
                for name, spec in inputs.items()
                if isinstance(spec, Mapping) and spec.get(_REQUIRED_KEY) is True
            )
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from _collect(child)


def _read_name(
    node: ast.expr | None, names: frozenset[str], get_methods: frozenset[str]
) -> str | None:
    """The required input ``x.name``, ``x["name"]`` or ``x.get("name")`` reads, if it is one."""
    key: object = None
    if isinstance(node, ast.Attribute):
        key = node.attr
    elif isinstance(node, ast.Subscript):
        key = getattr(node.slice, "value", None)
    elif isinstance(node, ast.Call) and len(node.args) == 1:
        if getattr(node.func, "attr", None) in get_methods:
            key = getattr(node.args[0], "value", None)
    return key if isinstance(key, str) and key in names else None


def _made_up(node: ast.expr, empty_values: frozenset[str]) -> bool:
    """Whether ``node`` is a made-up answer, not a computed one: a constant, a negated constant or
    one of the ``empty_values`` spellings (an empty container or a constructor with no argument)."""
    if isinstance(getattr(node, "op", None), ast.USub):
        node = getattr(node, "operand", node)
    return isinstance(node, ast.Constant) or ast.unparse(node) in empty_values


def _literal_return(line: ast.Return, empty_values: frozenset[str]) -> bool:
    """Whether ``line`` returns a made-up value or a container of constants."""
    value = line.value
    if isinstance(value, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
        return all(
            isinstance(part, (ast.Constant, ast.expr_context))
            for part in ast.iter_child_nodes(value)
        )
    return value is not None and _made_up(value, empty_values)


def _fallbacks(
    node: ast.BoolOp | ast.IfExp, names: frozenset[str], get_methods: frozenset[str]
) -> list[ast.expr]:
    """What an ``or`` or a conditional answers when the required input it reads is missing."""
    if isinstance(node, ast.BoolOp):
        read = isinstance(node.op, ast.Or) and _read_name(
            node.values[0], names, get_methods
        )
        return node.values[1:] if read else []
    tested, value, fallback = node.test, node.body, node.orelse
    if isinstance(tested, ast.Compare) and ast.unparse(tested.comparators[0]) == "None":
        if isinstance(tested.ops[0], ast.Is):
            value, fallback = fallback, value
        tested = tested.left
    same = ast.dump(tested) == ast.dump(value)
    return [fallback] if same and _read_name(value, names, get_methods) else []


def check_required_input_fallback(
    path: Path,
    source: str,
    required: tuple[str, ...],
    rules: Mapping[str, ModelValidatorRule],
) -> tuple[ModelValidationIssue, ...]:
    """Issues for one module under the ``required_input_fallback`` row, ordered by line.

    ``required`` is the input names the node's contract marks required; with none, the module is
    judged clean. Source that does not parse raises: a broken module must stop the validator
    instead of slipping past the refusal unread.
    """
    row = rules.get(RULE_REQUIRED_INPUT_FALLBACK)
    if row is None or not row.enabled:
        return ()
    get_methods = frozenset(rule_strings(row, "get_methods"))
    getattr_names = frozenset(rule_strings(row, "getattr_names"))
    marker = rule_string(row, "comment_prefix") + rule_string(row, "annotation_marker")
    empty_values = frozenset(rule_strings(row, "empty_values"))
    reason = rule_string(row, "reason")
    remediation = rule_string(row, "remediation")
    rule_string(row, "contract_file")  # a missing contract_file fails at load
    if not required:
        return ()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        raise ModelOnexError(
            message=f"{RULE_REQUIRED_INPUT_FALLBACK}: {path}: the module does not parse: {exc}",
            error_code=EnumCoreErrorCode.VALIDATION_ERROR,
        ) from exc
    names = frozenset(required)
    lines = source.splitlines()
    issues: list[ModelValidationIssue] = []

    def refuse(lineno: int, detail: str) -> None:
        if not is_annotated(lines, lineno, marker):
            issues.append(
                detector_issue(
                    row,
                    path,
                    lines,
                    lineno,
                    f"{reason} ({detail}; required {', '.join(sorted(names))})",
                    remediation,
                )
            )

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func, args = node.func, node.args
            index, shown = None, ""
            if isinstance(func, ast.Attribute) and func.attr in get_methods:
                if len(args) + len(node.keywords) >= 2:
                    index, shown = 0, f"{ast.unparse(func)}("
            elif isinstance(func, ast.Name) and func.id in getattr_names:
                if len(args) == 3:
                    index, shown = 1, f"{func.id}(..., "
            if index is not None:
                key = str(getattr(args[index], "value", None))
                if key in names:
                    refuse(node.lineno, f'{shown}"{key}", ...)')
        elif isinstance(node, (ast.BoolOp, ast.IfExp)):
            answers = _fallbacks(node, names, get_methods)
            if any(_made_up(answer, empty_values) for answer in answers):
                refuse(node.lineno, f"{ast.unparse(node)}: a literal default")
        elif isinstance(node, ast.ExceptHandler):
            body = [n for stmt in node.body for n in ast.walk(stmt)]
            returns = [
                n
                for n in body
                if isinstance(n, ast.Return) and _literal_return(n, empty_values)
            ]
            if returns and not any(isinstance(n, ast.Raise) for n in body):
                caught = ast.unparse(node.type) if node.type else "bare"
                refuse(returns[0].lineno, f"except {caught} returns a literal default")
    return tuple(sorted(issues, key=lambda i: i.line_number or 0))


__all__ = [
    "RULE_REQUIRED_INPUT_FALLBACK",
    "check_required_input_fallback",
    "required_inputs",
]
