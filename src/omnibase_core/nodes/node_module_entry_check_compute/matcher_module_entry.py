# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Pure text reading: ``python -m`` targets and a module's entry block."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Sequence

import yaml

from omnibase_core.models.nodes.module_entry_check.model_module_entry_target import (
    ModelModuleEntryTarget,
)
from omnibase_core.models.nodes.no_utcnow_check.model_source_file import ModelSourceFile

_INTERPRETER_RE = re.compile(r"^(?:python|python3|python3\.\d+)$")
_WORD_START_PREV = set(" \t\r\n;|&()<>")
_PRE_COMMIT_FILES = (".pre-commit-config.yaml", ".pre-commit-hooks.yaml")


def _strip_comments(command: str) -> str:
    lines = command.split("\n")
    stripped: list[str] = []
    for line in lines:
        in_single = False
        in_double = False
        escaped = False
        cut = len(line)
        for idx, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if ch == "\\" and not in_single:
                escaped = True
                continue
            if ch == "'" and not in_double:
                in_single = not in_single
                continue
            if ch == '"' and not in_single:
                in_double = not in_double
                continue
            if ch == "#" and not in_single and not in_double:
                if idx == 0 or line[idx - 1] in _WORD_START_PREV:
                    cut = idx
                    break
        stripped.append(line[:cut])
    return "\n".join(stripped)


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    buf: list[str] = []
    has_word = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            if has_word:
                tokens.append(("word", "".join(buf)))
                buf = []
                has_word = False
            i += 1
            continue
        if ch in ";|&()<>":
            if has_word:
                tokens.append(("word", "".join(buf)))
                buf = []
                has_word = False
            tokens.append(("sep", ch))
            i += 1
            continue
        if ch == "'":
            has_word = True
            i += 1
            while i < n and text[i] != "'":
                buf.append(text[i])
                i += 1
            if i < n:
                i += 1
            continue
        if ch == '"':
            has_word = True
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                    continue
                buf.append(text[i])
                i += 1
            if i < n:
                i += 1
            continue
        if ch == "\\" and i + 1 < n:
            has_word = True
            buf.append(text[i + 1])
            i += 2
            continue
        has_word = True
        buf.append(ch)
        i += 1
    if has_word:
        tokens.append(("word", "".join(buf)))
    return tokens


def _is_interpreter(word: str) -> bool:
    base = word.rsplit("/", 1)[-1]
    return bool(_INTERPRETER_RE.match(base))


def _is_script_argument(tokens: list[tuple[str, str]], index: int) -> bool:
    """A quoted word the shell runs itself: after ``-c``, or holding ``$(``."""
    word = tokens[index][1]
    if "$(" in word:
        return True
    previous = tokens[index - 1][1] if index else ""
    return bool(re.match(r"^-[A-Za-z]*c$", previous)) and " " in word


def _line_module_names(line: str) -> list[str]:
    tokens = _tokenize(line)
    results: list[str] = []
    for index, (kind, word) in enumerate(tokens):
        if kind != "word":
            continue
        if _is_script_argument(tokens, index):
            results.extend(module_names(word))
        elif _is_interpreter(word):
            found = _module_of_call(tokens, index + 1)
            if found is not None:
                results.append(found)
    return results


def _module_of_call(tokens: list[tuple[str, str]], start: int) -> str | None:
    """Read interpreter flags from ``start`` and return the ``-m`` module, if any."""
    index = start
    while index < len(tokens):
        kind, word = tokens[index]
        if kind != "word" or not word.startswith("-") or word in {"-", "--"}:
            return None
        takes_value = False
        for position, flag in enumerate(word[1:], start=1):
            rest = word[position + 1 :]
            if flag == "c":
                return None
            if flag == "m":
                if rest:
                    return rest.removeprefix("=")
                following = tokens[index + 1 : index + 2]
                return next((w for k, w in following if k == "word"), None)
            if flag in "WX":
                takes_value = not rest
                break
            if flag == "-":
                break
        index += 2 if takes_value else 1
    return None


def module_names(command: str) -> list[str]:
    """Return the module token of every ``python -m`` call in a shell command.

    Lines are read one at a time, after joining backslash continuations, so an
    unmatched quote (a heredoc with an apostrophe) cannot hide a later call.
    """
    joined = command.replace("\\\r\n", "").replace("\\\n", "")
    return [
        name
        for line in _strip_comments(joined).split("\n")
        for name in _line_module_names(line)
    ]


def has_entry_block(source: str) -> bool:
    """Say whether module source has a top-level ``__main__`` guard."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if not isinstance(test, ast.Compare):
            continue
        if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
            continue
        if len(test.comparators) != 1:
            continue
        left = test.left
        right = test.comparators[0]
        if (
            isinstance(left, ast.Name)
            and left.id == "__name__"
            and isinstance(right, ast.Constant)
            and right.value == "__main__"
        ):
            return True
        if (
            isinstance(right, ast.Name)
            and right.id == "__name__"
            and isinstance(left, ast.Constant)
            and left.value == "__main__"
        ):
            return True
    return False


def _command_nodes(
    node: yaml.Node, key_name: str, seen: set[int]
) -> Iterator[tuple[yaml.ScalarNode, str]]:
    """Yield each ``key_name`` scalar with its command, ``args`` appended."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from _command_nodes(item, key_name, seen)
    if not isinstance(node, yaml.MappingNode):
        return
    pairs = {key.value: value for key, value in node.value if hasattr(key, "value")}
    command = pairs.get(key_name)
    if isinstance(command, yaml.ScalarNode):
        args = pairs.get("args") if key_name == "entry" else None
        extra = (
            [item.value for item in args.value if isinstance(item, yaml.ScalarNode)]
            if isinstance(args, yaml.SequenceNode)
            else []
        )
        yield command, " ".join([command.value, *extra])
    for _, value in node.value:
        yield from _command_nodes(value, key_name, seen)


def _line_of(source_lines: list[str], start: int, module: str, occurrence: int) -> int:
    """1-based line of the ``occurrence``-th uncommented mention of ``module``."""
    pattern = re.compile(rf"(?<![\w.]){re.escape(module)}(?![\w.])")
    count = 0
    for index in range(start, len(source_lines)):
        text = _strip_comments(source_lines[index])
        for _ in pattern.finditer(text):
            if count == occurrence:
                return index + 1
            count += 1
    return start + 1


def command_targets(
    file: ModelSourceFile, scanned_packages: Sequence[str]
) -> tuple[list[ModelModuleEntryTarget], str | None]:
    """Targets of the scanned packages in one workflow, action or hook file."""
    key_name = "entry" if file.path.endswith(_PRE_COMMIT_FILES) else "run"
    try:
        root = yaml.compose(file.source, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        return [], f"{file.path}: not readable as YAML: {type(exc).__name__}"
    targets: list[ModelModuleEntryTarget] = []
    if root is None:
        return targets, None
    source_lines = file.source.split("\n")
    for node, command in _command_nodes(root, key_name, set()):
        seen: dict[str, int] = {}
        for module in module_names(command):
            if module.split(".")[0] not in scanned_packages:
                continue
            occurrence = seen.get(module, 0)
            seen[module] = occurrence + 1
            targets.append(
                ModelModuleEntryTarget(
                    path=file.path,
                    line=_line_of(
                        source_lines, node.start_mark.line, module, occurrence
                    ),
                    module=module,
                )
            )
    return targets, None
