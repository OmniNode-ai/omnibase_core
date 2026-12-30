# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Pure checker for K6 families O, G, F, P, S, H, B, K and A (OMN-21537, OMN-28034, OMN-28040).

Facts in (one file's path and text, a rule set), ``ModelValidationIssue`` out: no file
read, no clock, no environment. Every name, pattern, threshold and remediation text is a
``parameters`` entry of a rule row of ``contracts/hardcoded_model_literals.validation.yaml``;
a missing or mistyped entry raises while the rule set loads, so a broken contract fails
instead of passing every file. The three facts a repository supplies (the first-party
organisation, the registry repository names, the lab host names) are arguments of
``load_rule_set``.

* ``O``: an operational number bound to a name the row's patterns match, as an assignment, a
  call keyword, a parameter default or a ``Field(default=N)``, or passed to a call the row names.
  Every number above the row's floor counts, fractions included.
* ``G``: a first-party repository URL (host plus the organisation fact), f-strings included.
* ``F``: a filesystem location in code.
* ``P``: a literal list of registry repository names.
* ``S``: a ruling stamp bound as a value.
* ``H``: a literal list of lab host names.
* ``B``: a numeric budget, cap, window, bound or default assigned to a module-level constant.
* ``K``: a pod CPU, memory or ephemeral-storage quantity written in a manifest: under a
  ``limits`` or ``requests`` block, as the ``value`` of a patch whose ``path`` names one, or
  as a broker memory argument. A value the renderer fills (a placeholder) is not a quantity
  and passes; the default belongs in the contract and the override in the settings store.
* ``A``: a generic loopback, any-address or container-gateway host literal.

Two further kinds of family O (OMN-28658), Python only:

* a cut: a slice that is read, whose upper border is written or whose lower border is a
  negative written number. :func:`border_is_finding` states the exemptions.
* a written count: a written number under a name the row's ``default_name_parts`` list
  (rows, page size, pass mark and the like), as a parameter or ``Field`` default, a call
  keyword or an assignment in any scope, or under a name of the row's
  ``default_key_names`` list as a dictionary key or the second argument of ``.get``; not
  an enum member, not the start of a counter.

A border or a count is *written* when it can be worked out from the source of its own file
(:func:`written_number`). A written number minus anything is written, because the ceiling
stands in the source. An imported name is written whatever it holds: a value of the
settings store arrives as a parameter, a record's attribute or a return value, never by an
import. No other file is opened. The finding stands on the line of the cut or count, and on
each other line of this file that holds a number or imported name it was worked out from;
for an import the key holds the name as written and its import binding.

Such a finding is keyed by the chain of headers above its number and by the smallest simple
statement, signature or header that holds it, written back from the syntax tree, never by the
line: a changed number, cut value or owner makes a new key; line breaks, moves inside one arm and
edits of other statements do not. Known limit: two numbers that both stand on the list and change
places between two statements with the same text and the same chain of headers are not seen.
Not seen at all: whether what is cut is a result or a decoration; a number raised in the
file an imported name comes from (the listed cut stays and may not be copied); a value of a
local object, a call, a value read at run time, a base class of another file, a name a star
import brings, a ``slice()`` object, a walrus target, and a cut made by a shell or YAML
command other than those the row's text patterns name.

Python is judged on its syntax tree, so a comment is not there and a docstring is prose.
Other text forms are judged line by line with comments removed.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.common.model_validation_issue import ModelValidationIssue
from omnibase_core.models.contracts.subcontracts.model_validator_rule import (
    ModelValidatorRule,
)
from omnibase_core.models.validation.model_hardcoded_literal_rule_row import (
    ModelHardcodedLiteralRuleRow,
)
from omnibase_core.models.validation.model_hardcoded_literal_rule_set import (
    ModelHardcodedLiteralRuleSet,
)
from omnibase_core.validation.checker_hardcoded_model_views import (
    file_suffix,
    glob_regex,
    strip_comment,
)
from omnibase_core.validation.checker_rule_parameters import (
    rule_float,
    rule_int,
    rule_string,
    rule_strings,
)

if TYPE_CHECKING:
    from omnibase_core.validation.hardcoded_model_config.models import LiteralFamily

Hit = tuple[int, "LiteralFamily", str]
# A hit and, for the two kinds keyed by their place in the tree, the key text (else None).
KeyedHit = tuple[int, "LiteralFamily", str, str | None]
# A line a written value was worked out from: the node on that line; the statement or
# header whose key names it (None: the node itself); what stands there (``N = 300``,
# ``300``, ``imported N``); and the key of an imported name (None: keyed as said).
_Place = tuple[ast.expr | ast.alias, ast.AST | None, str, str | None]
# A value worked out from the source, and its places; a None value is a number that
# is in another file.
Written = tuple[float | None, tuple[_Place, ...]]

_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
_Comprehension = ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp

_FAMILY_KEY = "family"
_REMEDIATION_KEY = "remediation"


def _row(rule: ModelValidatorRule) -> ModelHardcodedLiteralRuleRow:
    return ModelHardcodedLiteralRuleRow(
        family=rule_string(rule, _FAMILY_KEY),
        rule_name=rule.rule_id,
        severity=rule.severity,
        remediation=rule_string(rule, _REMEDIATION_KEY),
    )


def load_rule_set(
    rules: Sequence[ModelValidatorRule],
    *,
    github_org: str,
    repository_names: Iterable[str],
    host_names: Iterable[str],
    python_suffixes: Iterable[str],
    slash_comment_suffixes: Iterable[str],
    no_comment_suffixes: Iterable[str],
    exclude_patterns: Iterable[str] = (),
) -> ModelHardcodedLiteralRuleSet:
    """Read the rule rows into a rule set; raise when any row is missing or mistyped.

    ``rules`` are the contract's rows, the disabled ones included, so a broken row fails
    even while its family is off. Only enabled rows judge.
    """
    by_family = {rule_string(rule, _FAMILY_KEY): rule for rule in rules}
    wanted = {"O", "G", "F", "P", "S", "H", "B", "K", "A"}
    missing = wanted - by_family.keys()
    if missing:
        raise ModelOnexError(
            message=f"contract has no rule row for families {sorted(missing)}",
            error_code=EnumCoreErrorCode.INVALID_CONFIGURATION,
        )
    o, g, f, p, s, h, b, k, a = (
        by_family[key] for key in ("O", "G", "F", "P", "S", "H", "B", "K", "A")
    )
    for pattern in (
        *rule_strings(o, "name_patterns"),
        *rule_strings(o, "text_patterns"),
        *rule_strings(o, "slash_text_patterns"),
        *rule_strings(a, "address_patterns"),
        *rule_strings(f, "parameter_name_patterns"),
        *rule_strings(f, "constant_name_patterns"),
        *rule_strings(b, "name_patterns"),
        rule_string(f, "dot_directory_pattern"),
        rule_string(g, "placeholder_pattern"),
        *rule_strings(g, "scheme_patterns"),
        rule_string(s, "stamp_pattern"),
        rule_string(s, "text_pattern"),
        rule_string(b, "text_pattern"),
        rule_string(k, "key_line_pattern"),
        rule_string(k, "quantity_pattern"),
        rule_string(k, "patch_path_pattern"),
        *rule_strings(k, "arg_patterns"),
    ):
        re.compile(pattern)
    return ModelHardcodedLiteralRuleSet(
        rows=tuple(_row(rule) for rule in rules if rule.enabled),
        o_name_patterns=rule_strings(o, "name_patterns"),
        o_call_names=rule_strings(o, "call_names"),
        o_value_floor=rule_float(o, "value_floor"),
        o_field_calls=rule_strings(o, "field_calls"),
        o_constraint_keywords=rule_strings(o, "constraint_keywords"),
        o_text_patterns=rule_strings(o, "text_patterns"),
        o_slash_text_patterns=rule_strings(o, "slash_text_patterns"),
        o_identifier_name_parts=rule_strings(o, "identifier_name_parts"),
        o_value_passthrough_calls=rule_strings(o, "value_passthrough_calls"),
        o_value_key_calls=rule_strings(o, "value_key_calls"),
        o_default_name_parts=rule_strings(o, "default_name_parts"),
        o_default_key_names=rule_strings(o, "default_key_names"),
        g_hosts=rule_strings(g, "hosts"),
        g_scheme_patterns=rule_strings(g, "scheme_patterns"),
        g_placeholder_pattern=rule_string(g, "placeholder_pattern"),
        g_org=github_org,
        f_home_calls=rule_strings(f, "home_calls"),
        f_parameter_name_patterns=rule_strings(f, "parameter_name_patterns"),
        f_dot_directory_pattern=rule_string(f, "dot_directory_pattern"),
        f_constant_name_patterns=rule_strings(f, "constant_name_patterns"),
        f_anchor_names=rule_strings(f, "anchor_names"),
        f_path_constructors=rule_strings(f, "path_constructors"),
        p_names=(*rule_strings(p, "extra_names"), *repository_names),
        p_min_members=rule_int(p, "min_members"),
        s_stamp_pattern=rule_string(s, "stamp_pattern"),
        s_text_pattern=rule_string(s, "text_pattern"),
        h_host_names=tuple(host_names),
        h_min_members=rule_int(h, "min_members"),
        b_name_patterns=rule_strings(b, "name_patterns"),
        b_value_floor=rule_float(b, "value_floor"),
        b_text_pattern=rule_string(b, "text_pattern"),
        k_suffixes=rule_strings(k, "suffixes"),
        k_block_keys=rule_strings(k, "block_keys"),
        k_resource_keys=rule_strings(k, "resource_keys"),
        k_key_line_pattern=rule_string(k, "key_line_pattern"),
        k_quantity_pattern=rule_string(k, "quantity_pattern"),
        k_patch_path_pattern=rule_string(k, "patch_path_pattern"),
        k_arg_patterns=rule_strings(k, "arg_patterns"),
        a_address_patterns=rule_strings(a, "address_patterns"),
        python_suffixes=tuple(python_suffixes),
        slash_comment_suffixes=tuple(slash_comment_suffixes),
        no_comment_suffixes=tuple(no_comment_suffixes),
        exclude_patterns=tuple(exclude_patterns),
    )


def _any_match(patterns: Iterable[str], name: str) -> bool:
    return any(re.search(pattern, name) for pattern in patterns)


def _number(node: ast.AST | None) -> float | None:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return node.value
    return None


def _callee_last(node: ast.Call) -> str:
    return _dotted(node.func).rsplit(".", 1)[-1]


def _field_default_node(
    node: ast.AST | None, rules: ModelHardcodedLiteralRuleSet
) -> ast.expr | None:
    """The default a ``Field(default=N)`` or ``Field(N)`` call declares, or None."""
    if not isinstance(node, ast.Call):
        return None
    callee = _dotted(node.func)
    if callee not in rules.o_field_calls:
        return None
    for kw in node.keywords:
        if kw.arg == "default":
            return kw.value
    if node.args and callee.rsplit(".", 1)[-1] == "Field":
        return node.args[0]
    return None


def _string(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return f"{head}.{node.attr}" if head else node.attr
    if isinstance(node, ast.Call):
        return _dotted(node.func)
    return ""


def _target_names(node: ast.Assign | ast.AnnAssign) -> Iterator[str]:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for target in targets:
        if isinstance(target, ast.Name):
            yield target.id
        elif isinstance(target, ast.Attribute):
            yield target.attr


def _docstring_ids(tree: ast.AST) -> frozenset[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and _string(first.value) is not None:
                ids.add(id(first.value))
    return frozenset(ids)


def _joined(node: ast.JoinedStr) -> str:
    """An f-string as text with each interpolation written as ``{}``."""
    return "".join(
        part.value
        if isinstance(part, ast.Constant) and isinstance(part.value, str)
        else "{}"
        for part in node.values
    )


def _members(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Tuple | ast.List | ast.Set):
        return [s for elt in node.elts if (s := _string(elt)) is not None]
    return []


def _path_literal(node: ast.AST, rules: ModelHardcodedLiteralRuleSet) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in rules.f_anchor_names:
            return True
        if (
            isinstance(child, ast.Call)
            and _dotted(child.func) in rules.f_path_constructors
            and any(_string(arg) is not None for arg in child.args)
        ):
            return True
    text = _string(node)
    return text is not None and "/" in text


def _url_pattern(
    rules: ModelHardcodedLiteralRuleSet, *, org_only: bool
) -> re.Pattern[str] | None:
    if not rules.g_org or not rules.g_hosts or not rules.g_scheme_patterns:
        return None
    schemes = "|".join(rules.g_scheme_patterns)
    hosts = "|".join(re.escape(h) for h in rules.g_hosts)
    org = re.escape(rules.g_org) + r"(?![\w\-])"
    tail = org if org_only else f"(?:{org}|{rules.g_placeholder_pattern})"
    return re.compile(f"(?:{schemes})(?:{hosts})[/:]{tail}")


def _first_match(patterns: Iterable[re.Pattern[str]], text: str) -> str | None:
    for pattern in patterns:
        if hit := pattern.search(text):
            return hit.group(0)
    return None


def border_is_finding(
    *,
    side: Literal["lower", "upper"],
    value: int,
    position_use: bool,
    identifier_value: bool,
    format_width: bool,
) -> bool:
    """Whether one written slice border is a finding (family O)."""
    if identifier_value or format_width:
        return False
    if abs(value) == 1 and position_use:
        return False
    if side == "upper":
        return value >= 0
    return value < 0


def _int_border(node: ast.expr | None) -> int | None:
    """A written whole number, signed, or None."""
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node, sign = node.operand, -1
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return sign * node.value
    return None


def _parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {
        child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
    }


def _own_nodes(scope: ast.AST) -> Iterator[ast.AST]:
    """The nodes of one scope; a nested definition is yielded and not entered."""
    pending = list(ast.iter_child_nodes(scope))
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, _FunctionNode | ast.ClassDef | ast.Lambda):
            pending.extend(ast.iter_child_nodes(node))


def _binds(scope: ast.AST, name: str) -> bool:
    """Whether the comprehension or lambda ``scope`` binds ``name`` itself."""
    targets: list[ast.AST]
    if isinstance(scope, _Comprehension):
        targets = [generator.target for generator in scope.generators]
    else:
        targets = [scope.args] if isinstance(scope, ast.Lambda) else []
    return any(
        (isinstance(node, ast.Name) and node.id == name)
        or (isinstance(node, ast.arg) and node.arg == name)
        for target in targets
        for node in ast.walk(target)
    )


def _bound_names(node: ast.AST) -> tuple[str, ...]:
    """The names ``node`` itself binds in its scope."""
    if isinstance(node, ast.Name):
        return () if isinstance(node.ctx, ast.Load) else (node.id,)
    if isinstance(node, ast.arg):
        return (node.arg,)
    if isinstance(node, ast.alias):
        return (node.asname or node.name.split(".")[0],)
    if isinstance(
        node,
        _FunctionNode | ast.ClassDef | ast.ExceptHandler | ast.MatchAs | ast.MatchStar,
    ):
        return (node.name,) if node.name else ()
    if isinstance(node, ast.MatchMapping) and node.rest:
        return (node.rest,)
    return ()


def _assigned(
    target: ast.AST, parents: Mapping[ast.AST, ast.AST]
) -> tuple[ast.stmt, ast.expr] | None:
    """The assignment statement and the expression that ``target`` is given.

    None for a loop, a ``with``, an augmented assignment or an unpacking of a value
    that is not written out beside it.
    """
    owner = parents.get(target)
    if isinstance(owner, ast.Assign):
        return (owner, owner.value) if target in owner.targets else None
    if isinstance(owner, ast.AnnAssign):
        if owner.target is target and owner.value is not None:
            return owner, owner.value
        return None
    if not isinstance(owner, ast.Tuple | ast.List):
        return None
    statement = parents.get(owner)
    if not (
        isinstance(target, ast.expr)
        and isinstance(statement, ast.Assign)
        and owner in statement.targets
        and isinstance(statement.value, ast.Tuple | ast.List)
        and len(statement.value.elts) == len(owner.elts)
        and not any(isinstance(e, ast.Starred) for e in owner.elts)
    ):
        return None
    return statement, statement.value.elts[owner.elts.index(target)]


class _Bindings:
    """Every name and class attribute one file binds, read once per scope."""

    def __init__(self, tree: ast.Module) -> None:
        self.tree = tree
        parents = _parent_map(tree)
        self.parents = parents
        self.classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        self._scopes: dict[ast.AST, dict[str, list[ast.AST]]] = {}
        # A name some function declares global or nonlocal and then binds.
        self.rebound: set[str] = set()
        self.attributes: dict[ast.ClassDef, dict[str, list[ast.AST]]] = {}
        for node in ast.walk(tree):
            if isinstance(node, _FunctionNode):
                own = list(_own_nodes(node))
                declared = {
                    name
                    for n in own
                    if isinstance(n, ast.Global | ast.Nonlocal)
                    for name in n.names
                }
                self.rebound |= declared & {
                    name for n in own for name in _bound_names(n)
                }
            elif isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
                owner = self.owner_class(node.value, node)
                if owner is not None:
                    table = self.attributes.setdefault(owner, {})
                    table.setdefault(node.attr, []).append(node)

    def scope(self, scope: ast.AST) -> dict[str, list[ast.AST]]:
        """The nodes that bind each name of a module, class or function."""
        if scope not in self._scopes:
            table: dict[str, list[ast.AST]] = {}
            outside: set[str] = set()
            for node in _own_nodes(scope):
                if isinstance(node, ast.Global | ast.Nonlocal):
                    outside.update(node.names)
                elif not isinstance(self.parents.get(node), ast.comprehension):
                    annotated = self.parents.get(node)
                    if isinstance(annotated, ast.AnnAssign) and annotated.value is None:
                        continue
                    for name in _bound_names(node):
                        table.setdefault(name, []).append(node)
            self._scopes[scope] = {
                name: nodes for name, nodes in table.items() if name not in outside
            }
        return self._scopes[scope]

    def nearest_class(self, node: ast.AST) -> ast.ClassDef | None:
        while node in self.parents:
            node = self.parents[node]
            if isinstance(node, ast.ClassDef):
                return node
        return None

    def owner_class(self, base: ast.expr, at: ast.AST) -> ast.ClassDef | None:
        """The class that ``self``, ``cls``, ``type(self)`` or a class name means."""
        if isinstance(base, ast.Call) and _dotted(base.func) == "type" and base.args:
            base = base.args[0]
        elif isinstance(base, ast.Attribute) and base.attr == "__class__":
            base = base.value
        if not isinstance(base, ast.Name):
            return None
        if base.id in ("self", "cls"):
            return self.nearest_class(at)
        return self.classes.get(base.id)

    def _import_place(self, alias: ast.alias, shown: str) -> _Place:
        statement = self.parents[alias]
        origin = alias.name
        if isinstance(statement, ast.ImportFrom):
            origin = f"{'.' * statement.level}{statement.module or ''}:{origin}"
        if alias.asname:
            origin = f"{origin} as {alias.asname}"
        chain = _place_key(statement, self.parents).removesuffix(ast.unparse(statement))
        return alias, None, f"imported {shown}", f"{chain}import {shown} from {origin}"

    def _attribute_nodes(
        self, owner: ast.ClassDef, name: str, seen: set[str]
    ) -> list[ast.AST]:
        """The bindings of a class attribute, searched up the bases of this file."""
        nodes = [
            *self.scope(owner).get(name, []),
            *self.attributes.get(owner, {}).get(name, []),
        ]
        seen.add(owner.name)
        for base in () if nodes else owner.bases:
            parent = self.classes.get(_dotted(base))
            if parent is not None and parent.name not in seen:
                return self._attribute_nodes(parent, name, seen)
        return nodes

    def _name_nodes(self, node: ast.Name) -> list[ast.AST]:
        """The bindings of the innermost scope that binds the name of ``node``."""
        current: ast.AST = node
        inside_function = False
        while current in self.parents:
            child, current = current, self.parents[current]
            if isinstance(current, ast.Lambda | _Comprehension):
                if child is not getattr(current, "args", None) and _binds(
                    current, node.id
                ):
                    return [
                        bound
                        for bound in ast.walk(current)
                        if isinstance(bound, ast.arg) and bound.arg == node.id
                    ] or [current]
                inside_function = True
                continue
            if isinstance(current, _FunctionNode):
                # A default or a decorator is read outside the function.
                if child is current.args or child in current.decorator_list:
                    continue
                inside_function = True
            elif isinstance(current, ast.ClassDef):
                if inside_function:
                    continue
            elif current is not self.tree:
                continue
            nodes = self.scope(current).get(node.id)
            if nodes:
                if node.id in self.rebound and not any(
                    isinstance(bound, ast.alias) for bound in nodes
                ):
                    return [current]
                return nodes
        return []

    def _binding_nodes(self, node: ast.expr) -> list[ast.AST]:
        if isinstance(node, ast.Name):
            return self._name_nodes(node)
        if isinstance(node, ast.Attribute):
            owner = self.owner_class(node.value, node)
            if owner is not None:
                return self._attribute_nodes(owner, node.attr, set())
        return []

    def _bound_value(self, bound: ast.AST) -> tuple[ast.AST, ast.expr] | None:
        """The statement or header that gives ``bound`` its value, and the value."""
        if isinstance(bound, ast.arg):
            arguments = self.parents.get(bound)
            if not isinstance(arguments, ast.arguments):
                return None
            for arg, default in _defaults(arguments):
                if arg is bound:
                    return default, default
            return None
        return _assigned(bound, self.parents)

    def follow(self, node: ast.expr, seen: frozenset[ast.AST]) -> Written | None:
        """What a name or attribute stands for, by the only binding it has.

        A name an import binds is written whatever it holds, as is an attribute of an
        imported module or object. A name bound twice, or by a loop, a comprehension,
        ``with`` or ``global``, is not written.
        """
        shown = ast.unparse(node)
        nodes = self._binding_nodes(node)
        aliases = [bound for bound in nodes if isinstance(bound, ast.alias)]
        if not nodes and isinstance(node, ast.Attribute):
            root: ast.expr = node
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                aliases = [
                    bound
                    for bound in self._name_nodes(root)
                    if isinstance(bound, ast.alias)
                ]
        if aliases:
            return None, tuple(self._import_place(alias, shown) for alias in aliases)
        if len(nodes) != 1 or nodes[0] in seen:
            return None
        given = self._bound_value(nodes[0])
        if given is None:
            return None
        found = written_number(given[1], self, seen | {nodes[0]})
        if found is None:
            return None
        value, places = found
        stated = "" if value is None else f" = {value}"
        return value, ((given[1], given[0], f"{shown}{stated}", None), *places)

    def text_length(self, node: ast.expr) -> int | None:
        """The length of the text literal a name's only binding gives it."""
        nodes = self._binding_nodes(node)
        given = self._bound_value(nodes[0]) if len(nodes) == 1 else None
        return None if given is None else _literal_length(given[1])

    def is_counter(self, target: ast.expr, statement: ast.AST) -> bool:
        """Whether the assigned name is stepped: ``x += 1`` or ``x = f(x)``."""
        if isinstance(target, ast.Attribute):
            owner = self.owner_class(target.value, target)
            if owner is None:
                return False
            nodes: list[ast.AST] = [
                *self.scope(owner).get(target.attr, []),
                *self.attributes.get(owner, {}).get(target.attr, []),
            ]
        elif isinstance(target, ast.Name):
            scope = statement
            while scope in self.parents:
                scope = self.parents[scope]
                if isinstance(scope, _FunctionNode | ast.ClassDef):
                    break
            nodes = self.scope(scope).get(target.id, [])
        else:
            return False
        for node in nodes:
            if isinstance(self.parents.get(node), ast.AugAssign):
                return True
            assigned = _assigned(node, self.parents)
            if assigned is not None and any(
                isinstance(n, ast.Name | ast.Attribute)
                and ast.unparse(n) == ast.unparse(node)
                for n in ast.walk(assigned[1])
            ):
                return True
        return False


def _name_parts(name: str) -> list[str]:
    """``head_sha`` and ``headSha`` are both ``["head", "sha"]``."""
    return [p.lower() for p in re.split(r"_+|(?<=[a-z0-9])(?=[A-Z])", name) if p]


def _value_name(node: ast.expr, rules: ModelHardcodedLiteralRuleSet) -> str | None:
    """The own name of a cut value, or the name of the call that produced it."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.BoolOp):
        return _value_name(node.values[0], rules)
    if isinstance(node, ast.Subscript):
        return _string(node.slice) or _value_name(node.value, rules)
    if not isinstance(node, ast.Call):
        return None
    callee = _callee_last(node)
    if callee in rules.o_value_key_calls:
        keys = (text for arg in node.args if (text := _string(arg)) is not None)
        return next(keys, None)
    if callee in rules.o_value_passthrough_calls:
        if isinstance(node.func, ast.Attribute):
            return _value_name(node.func.value, rules)
        return _value_name(node.args[0], rules) if node.args else None
    return callee


def _is_identifier(node: ast.expr, rules: ModelHardcodedLiteralRuleSet) -> bool:
    """Whether the last part of the value's name says identifier or time."""
    name = _value_name(node, rules)
    parts = _name_parts(name) if name else []
    return bool(parts) and parts[-1] in rules.o_identifier_name_parts


def _is_position_use(node: ast.expr, parents: Mapping[ast.AST, ast.AST]) -> bool:
    """Compared, tested as a condition, or with a text method called on it."""
    parent = parents.get(node)
    if isinstance(parent, ast.Compare):
        return True
    if isinstance(parent, ast.Attribute) and hasattr(str, parent.attr):
        call = parents.get(parent)
        return isinstance(call, ast.Call) and call.func is parent
    current: ast.AST = node
    while isinstance(parent, ast.BoolOp | ast.UnaryOp):
        if isinstance(parent, ast.UnaryOp):
            return isinstance(parent.op, ast.Not)
        current, parent = parent, parents.get(parent)
    if isinstance(parent, ast.If | ast.While | ast.IfExp | ast.Assert):
        return parent.test is current
    return isinstance(parent, ast.comprehension) and current in parent.ifs


def _is_format_width(
    node: ast.Subscript,
    width: int,
    parents: Mapping[ast.AST, ast.AST],
    resolve: Callable[[ast.expr | None], int | None],
) -> bool:
    """A border that belongs to a format, shown by the code around the slice.

    Either the slice is compared with a written text, list or tuple of exactly that
    length, or ``x[:N]`` and ``x[N:]`` of one name stay together in one tuple of two
    that is assigned to two names or returned.
    """
    parent = parents.get(node)
    if isinstance(parent, ast.Compare):
        if not all(isinstance(op, ast.Eq | ast.NotEq) for op in parent.ops):
            return False
        for other in (parent.left, *parent.comparators):
            text = _string(other)
            if text is not None and len(text) == abs(width):
                return True
            if isinstance(other, ast.List | ast.Tuple) and len(other.elts) == abs(
                width
            ):
                return True
        return False
    if not (isinstance(parent, ast.Tuple) and len(parent.elts) == 2):
        return False
    head, rest = parent.elts
    cut = node.slice
    if not (
        head is node
        and isinstance(cut, ast.Slice)
        and cut.lower is None
        and isinstance(rest, ast.Subscript)
        and isinstance(rest.slice, ast.Slice)
        and rest.slice.upper is None
        and resolve(rest.slice.lower) == width
        and isinstance(node.value, ast.Name | ast.Attribute)
        and ast.dump(node.value) == ast.dump(rest.value)
    ):
        return False
    owner = parents.get(parent)
    if isinstance(owner, ast.Return):
        return True
    if not (isinstance(owner, ast.Assign) and len(owner.targets) == 1):
        return False
    target = owner.targets[0]
    return (
        isinstance(target, ast.Tuple | ast.List)
        and len(target.elts) == 2
        and all(isinstance(element, ast.Name) for element in target.elts)
    )


def _arm(parent: ast.AST, child: ast.AST) -> str | None:
    """The body of ``parent`` that holds ``child``; None when its header does."""
    for field in ("body", "orelse", "finalbody", "handlers", "cases"):
        block = getattr(parent, field, None)
        if isinstance(block, list) and child in block:
            return field
    return None


def _header(node: ast.AST, held: ast.AST) -> str:
    """The header of a compound node, never its body."""
    if isinstance(node, _FunctionNode):
        decorator = next((d for d in node.decorator_list if d is held), None)
        if decorator is not None:
            return f"@{ast.unparse(decorator)} def {node.name}"
        returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        return f"def {node.name}({ast.unparse(node.args)}){returns}"
    if isinstance(node, ast.ClassDef):
        inside = ", ".join(ast.unparse(n) for n in (*node.bases, *node.keywords))
        decorators = "".join(f"@{ast.unparse(d)} " for d in node.decorator_list)
        return f"{decorators}class {node.name}({inside})"
    if isinstance(node, ast.If | ast.While):
        keyword = "if" if isinstance(node, ast.If) else "while"
        return f"{keyword} {ast.unparse(node.test)}"
    if isinstance(node, ast.For | ast.AsyncFor):
        return f"for {ast.unparse(node.target)} in {ast.unparse(node.iter)}"
    if isinstance(node, ast.With | ast.AsyncWith):
        return f"with {', '.join(ast.unparse(item) for item in node.items)}"
    if isinstance(node, ast.Match):
        return f"match {ast.unparse(node.subject)}"
    if isinstance(node, ast.match_case):
        guard = f" if {ast.unparse(node.guard)}" if node.guard else ""
        return f"case {ast.unparse(node.pattern)}{guard}"
    if isinstance(node, ast.ExceptHandler):
        caught = ast.unparse(node.type) if node.type else ""
        return f"except {caught} as {node.name}"
    return "try"


_Compound = (
    _FunctionNode,
    ast.ClassDef,
    ast.If,
    ast.While,
    ast.For,
    ast.AsyncFor,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.TryStar,
    ast.Match,
    ast.match_case,
    ast.ExceptHandler,
)


def _place_key(node: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> str:
    """The chain of headers above ``node``, then the simple statement or header of it."""
    path = [node]
    while path[-1] in parents:
        path.append(parents[path[-1]])
    path.reverse()
    chain: list[str] = []
    for owner, child in pairwise(path[1:]):
        if not isinstance(owner, _Compound):
            if isinstance(owner, ast.stmt):
                return "\n".join((*chain, ast.unparse(owner)))
            continue
        arm = _arm(owner, child)
        if arm is None:
            return "\n".join((*chain, _header(owner, child)))
        if isinstance(owner, _FunctionNode):
            chain.append(f"def {owner.name}")
        elif isinstance(owner, ast.ClassDef):
            chain.append(f"class {owner.name}")
        elif arm in ("handlers", "cases"):
            chain.append(_header(owner, child))
        else:
            chain.append(f"{_header(owner, child)} [{arm}]")
    return "\n".join((*chain, ast.unparse(path[-1])))


def _literal_length(node: ast.expr) -> int | None:
    """The length of a ``str`` or ``bytes`` literal."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str | bytes):
        return len(node.value)
    return None


def _read_default(node: ast.Call) -> ast.expr | None:
    """The default of ``.get(name, default)`` or ``os.getenv(name, default)``."""
    if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
        return node.args[1] if len(node.args) > 1 else None
    if _dotted(node.func) != "os.getenv":
        return None
    if len(node.args) > 1:
        return node.args[1]
    return next((kw.value for kw in node.keywords if kw.arg == "default"), None)


def _text_number(node: ast.expr) -> Written | None:
    """A number written as a text, as an environment default or for ``int()``."""
    text = _string(node)
    if text is None:
        return None
    for convert in (int, float):
        try:
            value = convert(text)
        except ValueError:
            continue
        return value, ((node, None, text, None),)
    return None


def _combined(
    parts: Sequence[Written], value: Callable[[list[float]], float]
) -> Written:
    """``parts`` as one written value; unknown when any part's number is elsewhere."""
    places = tuple(place for _value, held in parts for place in held)
    known = [number for number, _places in parts if number is not None]
    return value(known) if len(known) == len(parts) else None, places


def _written_call(
    node: ast.Call, scope: _Bindings, seen: frozenset[ast.AST]
) -> Written | None:
    name = _dotted(node.func)
    plain = not node.keywords and not any(isinstance(a, ast.Starred) for a in node.args)
    if name == "len" and plain and len(node.args) == 1:
        arg = node.args[0]
        length = _literal_length(arg)
        if length is None:
            length = scope.text_length(arg)
        if length is None:
            return None
        return length, ((arg, None, ast.unparse(arg), None),)
    if name in ("min", "max") and plain and len(node.args) > 1:
        parts = [written_number(arg, scope, seen) for arg in node.args]
        found = [part for part in parts if part is not None]
        # One written part bounds a min from above; a max needs every part written.
        if not found or (name == "max" and len(found) != len(parts)):
            return None
        return _combined(found, min if name == "min" else max)
    if name in ("int", "float") and plain and len(node.args) == 1:
        inner = written_number(node.args[0], scope, seen)
        return _text_number(node.args[0]) if inner is None else inner
    default = _read_default(node)
    if default is None:
        return None
    if name in ("os.getenv", "os.environ.get") and _string(default) is not None:
        return _text_number(default)
    return written_number(default, scope, seen)


def written_number(
    expression: ast.expr, scope: _Bindings, seen: frozenset[ast.AST] = frozenset()
) -> Written | None:
    """The value ``expression`` can be worked out to from the source; None: it cannot.

    ``scope`` holds the bindings of the file ``expression`` stands in; ``seen`` the
    bindings already followed, so that ``A = B; B = A`` ends.
    """
    if isinstance(expression, ast.Constant):
        number = _number(expression)
        if number is None:
            return None
        return number, ((expression, None, str(number), None),)
    if isinstance(expression, ast.Name | ast.Attribute):
        return scope.follow(expression, seen)
    if isinstance(expression, ast.UnaryOp):
        if not isinstance(expression.op, ast.USub | ast.UAdd):
            return None
        inner = written_number(expression.operand, scope, seen)
        if inner is None or isinstance(expression.op, ast.UAdd):
            return inner
        return _combined([inner], lambda known: -known[0])
    if isinstance(expression, ast.BinOp):
        left = written_number(expression.left, scope, seen)
        if left is None:
            return None
        right = written_number(expression.right, scope, seen)
        if isinstance(expression.op, ast.Sub):
            # A written number minus anything: the ceiling stands in the source.
            if right is None:
                return left
            return _combined([left, right], lambda known: known[0] - known[1])
        if right is None:
            return None
        if isinstance(expression.op, ast.Add):
            return _combined([left, right], sum)
        if isinstance(expression.op, ast.Mult):
            return _combined([left, right], lambda known: known[0] * known[1])
        if isinstance(expression.op, ast.FloorDiv):
            if right[0] == 0:
                right = None, right[1]
            return _combined([left, right], lambda known: known[0] // known[1])
        return None
    if isinstance(expression, ast.BoolOp):
        if not isinstance(expression.op, ast.Or):
            return None
        # ``x or 300``: the written part is the ceiling.
        operands = [written_number(v, scope, seen) for v in expression.values]
        return next((o for o in reversed(operands) if o is not None), None)
    if isinstance(expression, ast.IfExp):
        # ``300 if c else 500``: written when both branches are.
        body = written_number(expression.body, scope, seen)
        orelse = written_number(expression.orelse, scope, seen)
        if body is None or orelse is None:
            return None
        return _combined([body, orelse], lambda known: max(known, key=abs))
    if isinstance(expression, ast.Call):
        return _written_call(expression, scope, seen)
    return None


def _place_hits(
    found: Written, prefix: str, line: int, parents: Mapping[ast.AST, ast.AST]
) -> Iterator[KeyedHit]:
    """A finding on each other line the value was worked out from.

    A named definition and an imported name are always reported; a bare number or name
    only on a line that no finding of this value stands on yet.
    """
    covered = {line}
    for node, held, text, imported in found[1]:
        named = held is not None or imported is not None
        if not named and node.lineno in covered:
            continue
        covered.add(node.lineno)
        key = imported or _place_key(held or node, parents)
        yield node.lineno, "O", f"{prefix} {text}", key


def _cut_hits(
    tree: ast.Module,
    rules: ModelHardcodedLiteralRuleSet,
    bindings: _Bindings,
) -> Iterator[KeyedHit]:
    """A finding per written border, and one on each other line it was worked out from.

    Only a slice that is read is a cut: a slice assigned to or deleted is not. An
    imported number is taken for positive as written, so ``x[:N]`` and ``x[-N:]`` cut.
    """
    parents = bindings.parents
    reported: set[KeyedHit] = set()

    def resolve(border: ast.expr | None) -> int | None:
        found = None if border is None else written_number(border, bindings)
        value = None if found is None else found[0]
        return value if isinstance(value, int) else None

    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Subscript)
            and isinstance(node.slice, ast.Slice)
            and isinstance(node.ctx, ast.Load)
        ):
            continue
        borders: tuple[tuple[Literal["lower", "upper"], ast.expr | None], ...] = (
            ("lower", node.slice.lower),
            ("upper", node.slice.upper),
        )
        for side, border in borders:
            found = None if border is None else written_number(border, bindings)
            if border is None or found is None:
                continue
            negated = isinstance(border, ast.UnaryOp) and isinstance(
                border.op, ast.USub
            )
            value = found[0]
            if value is None:
                sign = -1 if negated else 1
                shown = ast.unparse(border)
            else:
                if not isinstance(value, int):
                    continue
                sign, shown = value, str(value)
            if not border_is_finding(
                side=side,
                value=sign if value is None else value,
                position_use=value is not None and _is_position_use(node, parents),
                identifier_value=_is_identifier(node.value, rules),
                format_width=isinstance(value, int)
                and _is_format_width(node, value, parents, resolve),
            ):
                continue
            matched = f"cut [{shown}:]" if side == "lower" else f"cut [:{shown}]"
            yield border.lineno, "O", matched, _place_key(border, parents)
            for hit in _place_hits(found, "cut border", border.lineno, parents):
                if hit not in reported:
                    reported.add(hit)
                    yield hit


def _is_counted_name(name: str, rules: ModelHardcodedLiteralRuleSet) -> bool:
    """Whether whole parts of ``name`` are one of the row's ``default_name_parts``."""
    joined = f"_{'_'.join(_name_parts(name))}_"
    return any(f"_{part}_" in joined for part in rules.o_default_name_parts)


def _is_enum(node: ast.AST | None) -> bool:
    return isinstance(node, ast.ClassDef) and any(
        _dotted(base).rsplit(".", 1)[-1].endswith(("Enum", "Flag", "Choices"))
        for base in node.bases
    )


def _assignments(
    node: ast.Assign | ast.AnnAssign, parents: Mapping[ast.AST, ast.AST]
) -> Iterator[tuple[ast.expr, ast.expr]]:
    """Each target of the statement with the expression it is given."""
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for target in targets:
        if isinstance(target, ast.Tuple | ast.List):
            elements = target.elts
        else:
            elements = [target]
        for element in elements:
            assigned = _assigned(element, parents)
            if assigned is not None:
                yield element, assigned[1]


def _keyed_values(
    node: ast.AST, rules: ModelHardcodedLiteralRuleSet
) -> Iterator[tuple[str, ast.expr]]:
    """``(key, value)`` of a dictionary entry, ``.get`` default or string subscript.

    Only a key that is exactly one of the row's ``default_key_names`` counts: a fact
    such as ``{"count": 3}`` is no limit.
    """
    pairs: list[tuple[ast.expr | None, ast.expr]] = []
    if isinstance(node, ast.Dict):
        pairs = list(zip(node.keys, node.values, strict=True))
    elif isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            pairs = [(node.args[0], node.args[1])] if len(node.args) > 1 else []
    elif isinstance(node, ast.Assign):
        pairs = [
            (target.slice, node.value)
            for target in node.targets
            if isinstance(target, ast.Subscript)
        ]
    for key, value in pairs:
        name = _string(key)
        if name in rules.o_default_key_names:
            yield name, value


def _count_hits(
    tree: ast.Module,
    rules: ModelHardcodedLiteralRuleSet,
    bindings: _Bindings,
    named: Sequence[Hit],
) -> Iterator[KeyedHit]:
    """Written numbers under a count's name, wherever the name stands.

    A parameter or ``Field`` default, a call keyword, and an assignment to a name or an
    attribute in any scope. Not an enum member, and not the start of a counter (a name
    the same scope steps with ``+=`` or from its own value). A number that a name
    pattern or the module budget rule already reports on its line (``named``) is not
    counted twice.
    """
    reported = {(line, matched) for line, family, matched in named if family in "OB"}
    parents = bindings.parents
    for node in ast.walk(tree):
        # (matched-text prefix, name, number node)
        declared: list[tuple[str, str, ast.expr]] = []
        keyed = [("count", *pair) for pair in _keyed_values(node, rules)]
        if isinstance(node, ast.Assign | ast.AnnAssign):
            default = _field_default_node(node.value, rules)
            if default is not None:
                declared = [("default", name, default) for name in _target_names(node)]
            elif not _is_enum(parents.get(node)):
                for target, value in _assignments(node, parents):
                    if bindings.is_counter(target, node):
                        continue
                    if isinstance(target, ast.Name):
                        declared.append(("count", target.id, value))
                    elif isinstance(target, ast.Attribute):
                        declared.append(("count", target.attr, value))
        elif isinstance(node, ast.arguments):
            declared = [
                ("default", arg.arg, default) for arg, default in _defaults(node)
            ]
        elif isinstance(node, ast.Call):
            field = _dotted(node.func) in rules.o_field_calls
            declared = [
                ("count", kw.arg, kw.value)
                for kw in node.keywords
                if kw.arg and not (field and kw.arg in rules.o_constraint_keywords)
            ]
        counted = [item for item in declared if _is_counted_name(item[1], rules)]
        for kind, name, written in [*counted, *keyed]:
            found = written_number(written, bindings)
            if found is None:
                continue
            number = found[0]
            if number is not None and number <= rules.o_value_floor:
                continue
            shown = ast.unparse(written) if number is None else number
            line = written.lineno
            if (line, f"{name}={shown}") in reported or (
                line,
                f"{name} = {shown}",
            ) in reported:
                continue
            yield line, "O", f"{kind} {name}={shown}", _place_key(written, parents)
            yield from _place_hits(found, "count value", line, parents)


def _defaults(node: ast.arguments) -> list[tuple[ast.arg, ast.expr]]:
    positional = [*node.posonlyargs, *node.args]
    defaults = node.defaults
    pairs = list(
        zip(positional[len(positional) - len(defaults) :], defaults, strict=True)
    )
    pairs += [
        (arg, default)
        for arg, default in zip(node.kwonlyargs, node.kw_defaults, strict=True)
        if default is not None
    ]
    return pairs


def _python_hits(
    tree: ast.Module, rules: ModelHardcodedLiteralRuleSet
) -> Iterator[Hit]:
    families = rules.families()
    docs = _docstring_ids(tree)
    plain_url = _url_pattern(rules, org_only=True)
    fstring_url = _url_pattern(rules, org_only=False)
    stamp = re.compile(rules.s_stamp_pattern)
    dot_dir = re.compile(rules.f_dot_directory_pattern)
    hosts = {h.lower() for h in rules.h_host_names}
    repos = set(rules.p_names)
    address = [re.compile(pattern) for pattern in rules.a_address_patterns]
    module_level = {id(node) for node in tree.body}
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Assign | ast.AnnAssign):
            value = node.value
            for name in _target_names(node):
                number = _number(value)
                declared = (
                    number
                    if number is not None
                    else _number(_field_default_node(value, rules))
                )
                if (
                    "O" in families
                    and declared is not None
                    and declared > rules.o_value_floor
                    and _any_match(rules.o_name_patterns, name)
                ):
                    yield line, "O", f"{name} = {declared}"
                if (
                    "B" in families
                    and id(node) in module_level
                    and number is not None
                    and number > rules.b_value_floor
                    and _any_match(rules.b_name_patterns, name)
                ):
                    yield line, "B", f"{name} = {number}"
                text = _string(value)
                if (
                    "F" in families
                    and text is not None
                    and dot_dir.search(text)
                    and _any_match(rules.f_parameter_name_patterns, name)
                ):
                    yield line, "F", f"{name} = {text!r}"
                if (
                    "F" in families
                    and id(node) in module_level
                    and value is not None
                    and _any_match(rules.f_constant_name_patterns, name)
                    and _path_literal(value, rules)
                ):
                    yield line, "F", name
        elif isinstance(node, ast.Call):
            callee = _dotted(node.func)
            if "O" in families:
                constraint = callee in rules.o_field_calls
                for kw in node.keywords:
                    number = _number(kw.value)
                    if (
                        kw.arg
                        and number is not None
                        and number > rules.o_value_floor
                        and not (constraint and kw.arg in rules.o_constraint_keywords)
                        and _any_match(rules.o_name_patterns, kw.arg)
                    ):
                        yield kw.value.lineno, "O", f"{kw.arg}={number}"
                last = callee.rsplit(".", 1)[-1]
                first = _number(node.args[0]) if node.args else None
                if (
                    last in rules.o_call_names
                    and first is not None
                    and first > rules.o_value_floor
                ):
                    yield line, "O", f"{last}({first})"
            if "F" in families and any(
                callee == call or callee.endswith("." + call)
                for call in rules.f_home_calls
            ):
                yield line, "F", callee
        elif isinstance(node, ast.arguments):
            for arg, default in _defaults(node):
                number = _number(default)
                text = _string(default)
                if (
                    "O" in families
                    and number is not None
                    and number > rules.o_value_floor
                    and _any_match(rules.o_name_patterns, arg.arg)
                ):
                    yield default.lineno, "O", f"{arg.arg}={number}"
                if (
                    "F" in families
                    and text is not None
                    and dot_dir.search(text)
                    and _any_match(rules.f_parameter_name_patterns, arg.arg)
                ):
                    yield default.lineno, "F", f"{arg.arg}={text!r}"
        if isinstance(node, ast.JoinedStr):
            rendered = _joined(node)
            if "G" in families and fstring_url is not None:
                hit = fstring_url.search(rendered)
                if hit:
                    yield line, "G", hit.group(0)
            if "S" in families and (hit_s := stamp.search(rendered)):
                yield line, "S", hit_s.group(0)
            if "A" in families and (hit_a := _first_match(address, rendered)):
                yield line, "A", hit_a
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docs:
                continue
            if "G" in families and plain_url is not None:
                hit = plain_url.search(node.value)
                if hit:
                    yield node.lineno, "G", hit.group(0)
            if "S" in families and (hit_s := stamp.search(node.value)):
                yield node.lineno, "S", hit_s.group(0)
            if "A" in families and (hit_a := _first_match(address, node.value)):
                yield node.lineno, "A", hit_a
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            names = _members(node)
            if "H" in families and sum(n.lower() in hosts for n in names) >= max(
                rules.h_min_members, 1
            ):
                yield line, "H", ",".join(names)
            if "P" in families and sum(n in repos for n in names) >= max(
                rules.p_min_members, 1
            ):
                yield line, "P", ",".join(names)


def _flow_members(line: str) -> Iterator[list[str]]:
    for match in re.finditer(r"\[([^\[\]]*)\]", line):
        yield [m.strip().strip("'\"") for m in match.group(1).split(",") if m.strip()]


def _text_hits(
    path: str, text: str, rules: ModelHardcodedLiteralRuleSet
) -> Iterator[Hit]:
    families = rules.families()
    url = _url_pattern(rules, org_only=False)
    hosts = {h.lower() for h in rules.h_host_names}
    repos = set(rules.p_names)
    address = [re.compile(pattern) for pattern in rules.a_address_patterns]
    slash_form = file_suffix(path) in rules.slash_comment_suffixes
    for n, raw in enumerate(text.splitlines(), start=1):
        line = strip_comment(
            path, raw, rules.slash_comment_suffixes, rules.no_comment_suffixes
        )
        if not line.strip():
            continue
        if "O" in families:
            patterns = (
                (*rules.o_text_patterns, *rules.o_slash_text_patterns)
                if slash_form
                else rules.o_text_patterns
            )
            for pattern in patterns:
                if hit := re.search(pattern, line):
                    yield n, "O", hit.group(0)
                    break
        if "G" in families and url is not None and (hit := url.search(line)):
            yield n, "G", hit.group(0)
        if "S" in families and (hit := re.search(rules.s_text_pattern, line)):
            yield n, "S", hit.group(0)
        if "B" in families and (hit := re.search(rules.b_text_pattern, line)):
            yield n, "B", hit.group(0)
        if "A" in families and (matched_a := _first_match(address, line)):
            yield n, "A", matched_a
        for names in _flow_members(line):
            if "H" in families and sum(m.lower() in hosts for m in names) >= max(
                rules.h_min_members, 1
            ):
                yield n, "H", ",".join(names)
            if "P" in families and sum(m in repos for m in names) >= max(
                rules.p_min_members, 1
            ):
                yield n, "P", ",".join(names)


def _resource_hits(
    path: str, text: str, rules: ModelHardcodedLiteralRuleSet
) -> Iterator[Hit]:
    """Family K: pod resource quantities written in a YAML manifest.

    Three shapes: a ``limits``/``requests`` block (or flow mapping) whose resource keys carry
    a quantity; a patch item whose ``path`` names a resource and whose ``value`` is a quantity;
    and a container argument the row's ``arg_patterns`` match. Indentation decides where a
    block ends, so a sibling key closes it.
    """
    if file_suffix(path) not in rules.k_suffixes:
        return
    key_line = re.compile(rules.k_key_line_pattern)
    quantity = re.compile(rules.k_quantity_pattern)
    patch_path = re.compile(rules.k_patch_path_pattern)
    args = [re.compile(pattern) for pattern in rules.k_arg_patterns]
    blocks = set(rules.k_block_keys)
    resources = set(rules.k_resource_keys)
    flow_pair = (
        re.compile(
            r"(?P<key>"
            + "|".join(re.escape(r) for r in sorted(resources))
            + r")\s*:\s*(?P<value>[^,}]+)"
        )
        if resources
        else None
    )
    block_col: int | None = None
    patch_col: int | None = None
    for n, raw in enumerate(text.splitlines(), start=1):
        line = strip_comment(
            path, raw, rules.slash_comment_suffixes, rules.no_comment_suffixes
        )
        if not line.strip():
            continue
        for pattern in args:
            if hit := pattern.search(line):
                yield n, "K", hit.group(0).strip()
                break
        match = key_line.match(line)
        if match is None:
            continue
        col = len(match.group("lead"))
        item_start = "-" in match.group("lead")
        key = match.group("key").strip("\"'")
        value = (match.group("value") or "").strip()
        if block_col is not None and col <= block_col:
            block_col = None
        if patch_col is not None and (
            col < patch_col or (col == patch_col and item_start)
        ):
            patch_col = None
        if block_col is not None and key in resources and quantity.match(value):
            yield n, "K", f"{key}: {value}"
            continue
        if key in blocks:
            if not value:
                block_col = col
            elif value.startswith("{") and flow_pair is not None:
                for pair in flow_pair.finditer(value):
                    if quantity.match(pair.group("value").strip()):
                        yield n, "K", pair.group(0).strip()
                        break
            continue
        if key == "path" and patch_path.search(value):
            patch_col = col
            continue
        if (
            patch_col is not None
            and key == "value"
            and col == patch_col
            and quantity.match(value)
        ):
            yield n, "K", f"{key}: {value}"


def scan_keyed(
    path: str, text: str, rules: ModelHardcodedLiteralRuleSet
) -> list[KeyedHit]:
    """Every ``(line, family, matched text, key text)`` hit, in line order.

    A hit whose key text is None is keyed by its line: one per family per line, and a line
    judged ``O`` is not also judged ``B``. A cut or a written count carries its own key
    text and is never merged with another hit.
    """
    posix = path.replace("\\", "/").removeprefix("./")
    if not rules.families() or any(
        glob_regex(glob).match(posix) for glob in rules.exclude_patterns
    ):
        return []
    hits: Iterable[Hit]
    placed: list[KeyedHit] = []
    if file_suffix(path) in rules.python_suffixes:
        try:
            tree = ast.parse(text)
        except SyntaxError:
            hits = _text_hits(path, text, rules)
        else:
            hits = _python_hits(tree, rules)
            if "O" in rules.families():
                bindings = _Bindings(tree)
                hits = list(hits)
                placed = list(_cut_hits(tree, rules, bindings))
                borders = {(hit[0], hit[3]) for hit in placed}
                for hit in _count_hits(tree, rules, bindings, hits):
                    # A count's own line that a border already reports, or a line a
                    # count's value shares with a finding, is not reported twice.
                    if hit[2].startswith("count ") and (hit[0], hit[3]) in borders:
                        continue
                    if hit[2].startswith("count value ") and any(
                        (hit[0], hit[3]) == (other[0], other[3]) for other in placed
                    ):
                        continue
                    placed.append(hit)
    else:
        hits = _text_hits(path, text, rules)
    if "K" in rules.families():
        hits = [*hits, *_resource_hits(path, text, rules)]
    seen: dict[tuple[int, LiteralFamily], Hit] = {}
    for plain in hits:
        seen.setdefault((plain[0], plain[1]), plain)
    # One finding per line for the numeric families: a line O already judges is not also B.
    operational = {line for line, family in seen if family == "O"}
    by_line: list[KeyedHit] = [
        (*seen[key], None)
        for key in sorted(seen)
        if not (key[1] == "B" and key[0] in operational)
    ]
    return sorted([*by_line, *placed], key=lambda hit: (hit[0], hit[1]))


def scan_literals(
    path: str, text: str, rules: ModelHardcodedLiteralRuleSet
) -> list[Hit]:
    """Every ``(line, family, matched text)`` hit of :func:`scan_keyed`."""
    return [
        (line, family, matched)
        for line, family, matched, _key in scan_keyed(path, text, rules)
    ]


def merge_line_hits(
    line_hits: Mapping[tuple[int, LiteralFamily], str],
    path: str,
    text: str,
    rules: ModelHardcodedLiteralRuleSet | None,
    families: set[LiteralFamily],
    order: Mapping[str, int],
) -> list[tuple[int, LiteralFamily, str, str]]:
    """Join a caller's one-per-line hits with the literal hits of ``text``.

    Returns ``(line, family, matched, key text)`` in line and family order. A hit keyed
    by its line is one per line and family, the caller's first; a cut or a written count
    stands beside them under its own key text.
    """
    merged: dict[tuple[int, LiteralFamily], str] = dict(line_hits)
    placed: list[tuple[int, LiteralFamily, str, str]] = []
    for line, family, matched, key in scan_keyed(path, text, rules) if rules else ():
        if family not in families:
            continue
        if key is None:
            merged.setdefault((line, family), matched)
        else:
            placed.append((line, family, matched, key))
    lines = text.splitlines()
    whole: list[tuple[int, LiteralFamily, str, str]] = [
        (number, family, matched, lines[number - 1])
        for (number, family), matched in merged.items()
    ]
    joined: list[tuple[int, LiteralFamily, str, str]] = [*whole, *placed]
    joined.sort(key=lambda hit: (hit[0], order[hit[1]]))
    return joined


def check_text(
    path: str, text: str, rules: ModelHardcodedLiteralRuleSet
) -> tuple[ModelValidationIssue, ...]:
    """Facts in, issues out: one issue per hit, carrying its rule row's id and remediation."""
    rows: Mapping[str, ModelHardcodedLiteralRuleRow] = {
        row.family: row for row in rules.rows
    }
    return tuple(
        ModelValidationIssue(
            severity=rows[family].severity,
            message=f"{rows[family].rule_name}: {matched}",
            code=rows[family].rule_name,
            file_path=Path(path),
            line_number=line,
            rule_name=rows[family].rule_name,
            suggestion=rows[family].remediation,
            context={"family": family, "matched": matched},
        )
        for line, family, matched in scan_literals(path, text, rules)
    )


__all__ = [
    "Hit",
    "KeyedHit",
    "border_is_finding",
    "check_text",
    "load_rule_set",
    "merge_line_hits",
    "scan_keyed",
    "scan_literals",
]
