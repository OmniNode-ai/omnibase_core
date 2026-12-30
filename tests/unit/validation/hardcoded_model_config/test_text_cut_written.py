# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A border that can be worked out from its own file is written, in any form (OMN-28658 AC1).

One rule decides it: numbers, a written number minus anything, arithmetic of written
parts, names bound once to a written value, and every imported name. What is read at
run time passes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from .cut_support import (
    BASELINE_PATH,
    SOURCE_PATH,
    check_all,
    commit_all,
    findings,
    places,
    refused,
    runtime,
    stage_all,
    write,
    write_list,
)

pytestmark = pytest.mark.unit


def _fn(*body: str, args: str = "") -> str:
    return "\n".join([f"def f({args}):", *(f"    {line}" for line in body)]) + "\n"


def _lines(source: str) -> set[int]:
    return {line for line, _family in places(source)}


_SENTINEL = '_TRUNCATION_SENTINEL: str = "\\n... [diff truncated]"\n'

_REFUSED = {
    "imported_constant": (
        "from .limits import MAX_ERROR_CHARS\n"
        + _fn("return stderr[:MAX_ERROR_CHARS]", args="stderr"),
        {1, 3},
    ),
    "computed_border_named": (
        "LIMIT = 300\n" + _fn("return t[: LIMIT - 3]", args="t"),
        {1, 3},
    ),
    "computed_border_numbers": (_fn("return t[: 300 - 3]", args="t"), {2}),
    "parameter_default": (
        _fn("return t[:shown]", args="t, shown=300"),
        {1, 2},
    ),
    "adapter_code_review": (
        "_MAX_DIFF_CHARS: int = 32_000\n"
        + _SENTINEL
        + _fn(
            "return diff_stripped[: _MAX_DIFF_CHARS - len(_TRUNCATION_SENTINEL)]",
            args="diff_stripped",
        ),
        {1, 4},
    ),
    "adapter_documentation": (
        "_MAX_SOURCE_CHARS: int = 32_000\n"
        + _SENTINEL
        + _fn(
            "return source_stripped[: _MAX_SOURCE_CHARS - len(_TRUNCATION_SENTINEL)]",
            args="source_stripped",
        ),
        {1, 4},
    ),
    "adapter_test_boilerplate": (
        "_MAX_SOURCE_CHARS: int = 24_000\n"
        + _SENTINEL
        + _fn(
            "return source_stripped[: _MAX_SOURCE_CHARS - len(_TRUNCATION_SENTINEL)]",
            args="source_stripped",
        ),
        {1, 4},
    ),
    "sentinel_length_alone": (
        _SENTINEL + _fn("return text[: len(_TRUNCATION_SENTINEL)]", args="text"),
        {3},
    ),
    "daily_line": (
        "DETAIL_LIMIT = 300\n"
        + _fn(
            "return first[: max(DETAIL_LIMIT - len(suffix), 0)] + suffix",
            args="first, suffix",
        ),
        {1, 3},
    ),
    "cloud_session": (
        "from .limits import CLOUD_PROMPT_MAX\n"
        + _fn(
            "body = (",
            "    brief",
            "    if len(head) + len(brief) <= CLOUD_PROMPT_MAX",
            "    else (",
            "        brief[: CLOUD_PROMPT_MAX - len(head) - 120]",
            '        + "cut"',
            "    )",
            ")",
            "return body",
            args="brief, head",
        ),
        {1, 7},
    ),
    "unknown_mark": (_fn("return t[: 300 - len(mark)]", args="t, mark"), {2}),
    "min_with_a_written_part": (_fn("return t[: min(len(t), 300)]", args="t"), {2}),
    "max_of_written_parts": (_fn("return t[: max(300, 500)]", args="t"), {2}),
    "or_a_number": (_fn("return t[: n or 300]", args="t, n"), {2}),
    "number_if": (_fn("return t[: 300 if c else 500]", args="t, c"), {2}),
    "get_default": (_fn('return t[: cfg.get("shown", 300)]', args="t, cfg"), {2}),
    "environment_default": (
        "import os\n" + _fn('return t[: int(os.getenv("SHOWN", "300"))]', args="t"),
        {3},
    ),
    "len_of_a_literal": (_fn('return t[: len("truncated here")]', args="t"), {2}),
    "arithmetic": (_fn("return t[: 3 * 100 + 2 // 1]", args="t"), {2}),
    "class_constant_of_a_base": (
        "class B:\n    N = 300\n\n\nclass C(B):\n    def f(self, t):\n"
        "        return t[: self.N - len(self.mark)]\n",
        {2, 7},
    ),
    "chain_of_names": ("A = 300\nB = A\n" + _fn("return t[:B]", args="t"), {1, 2, 4}),
    "import_under_type_checking": (
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from limits import SHOWN\n" + _fn("return t[:SHOWN]", args="t"),
        {3, 5},
    ),
    "import_inside_a_function": (
        _fn("from limits import SHOWN", "return t[:SHOWN]", args="t"),
        {2, 3},
    ),
    "relative_module": (
        "from . import limits\n" + _fn("return t[: limits.SHOWN]", args="t"),
        {1, 3},
    ),
    "imported_under_another_name": (
        "from limits import FIRST as shown\n" + _fn("return t[:shown]", args="t"),
        {1, 3},
    ),
    "imported_module": (
        "import limits\n" + _fn("return t[: limits.SHOWN]", args="t"),
        {1, 3},
    ),
    "imported_object_attribute": (
        "from conf import settings\n" + _fn("return t[: settings.shown]", args="t"),
        {1, 3},
    ),
    "imported_negative": (
        "from limits import TAIL\n" + _fn("return t[-TAIL:]", args="t"),
        {1, 3},
    ),
    "imported_and_shadowed_by_a_written_default": (
        "from limits import SHOWN\n" + _fn("return t[:SHOWN]", args="t, SHOWN=300"),
        {2, 3},
    ),
}


@pytest.mark.parametrize(
    ("source", "lines"), list(_REFUSED.values()), ids=list(_REFUSED)
)
def test_text_cut_written_border_is_refused(source: str, lines: set[int]) -> None:
    assert _lines(source) == lines
    assert {family for _line, family in places(source)} == {"O"}


@pytest.mark.parametrize(
    "source",
    [
        # What stays after a lower bound is no ceiling.
        _fn("return t[: len(t) - 300]", args="t"),
        _fn("return t[: len(t) - 3]", args="t"),
        _fn("return t[: limit - 3]", args="t, limit"),
        _fn("return t[: min(a, b)]", args="t, a, b"),
        _fn("return t[: max(300, n)]", args="t, n"),
        _fn("return t[: max(len(t) - 300, 0)]", args="t"),
        _fn("return t[:n]", args="t, n"),
        # A parameter without a default hides an import of its name.
        "from limits import SHOWN\n" + _fn("return t[:SHOWN]", args="t, SHOWN"),
        # An imported function that is called.
        "from limits import limit_of\n" + _fn("return t[: limit_of(t)]", args="t"),
        # A star import binds the name nowhere in the file.
        "from limits import *\n" + _fn("return t[:SHOWN]", args="t"),
        "A = B\nB = A\n" + _fn("return t[:A]", args="t"),
        # A class attribute from a base class of another file.
        "from base import B\n\n\nclass C(B):\n    def f(self, t):\n"
        "        return t[: self.N]\n",
        _fn("return t[: self.settings.shown]", args="self, t"),
        _fn("return t[: record.shown]", args="t, record"),
        _fn("n = read()", "return t[: len(n)]", args="t"),
        _fn("return t[: offset + 3]", args="t, offset"),
        # A choice with a branch that is read is not worked out from the source.
        _fn("return t[: n if n else 500]", args="t, n"),
    ],
)
def test_text_cut_value_read_at_run_time_passes(source: str) -> None:
    assert findings(source) == []


def test_text_cut_computed_number_is_the_one_reported() -> None:
    assert [f.matched_text for f in findings(_fn("return t[: 300 - 3]", args="t"))] == [
        "cut [:297]"
    ]


def test_text_cut_number_on_its_own_line_is_a_finding_there() -> None:
    source = _fn("return t[: max(", "    300,", "    500,", ")]", args="t")
    assert _lines(source) == {2, 3, 4}


_TWO_IMPORTS = "from limits import FIRST, SECOND as shown\n" + _fn(
    "return a[:FIRST], b[:shown]", args="a, b"
)


@pytest.mark.parametrize(
    "after",
    [
        # Another original name under the same local name, on one physical line.
        _TWO_IMPORTS.replace("SECOND as shown", "THIRD as shown"),
        # Another depth of the module.
        _TWO_IMPORTS.replace("from limits", "from .limits"),
        _TWO_IMPORTS.replace("from limits", "from other"),
    ],
)
def test_text_cut_import_binding_is_part_of_the_key(after: str) -> None:
    new = refused(_TWO_IMPORTS, after)
    assert new
    assert {line for line, _family in new} == {1}


def test_text_cut_only_the_second_of_two_imported_bindings_changes() -> None:
    after = _TWO_IMPORTS.replace("SECOND as shown", "THIRD as shown")
    assert refused(_TWO_IMPORTS, after) == [(1, "O")]


def test_text_cut_relative_depth_of_an_import_is_two_keys() -> None:
    before = "from .limits import SHOWN\n" + _fn("return t[:SHOWN]", args="t")
    assert refused(before, before.replace(".limits", "..limits")) == [(1, "O")]


def test_text_cut_imported_name_is_part_of_the_key() -> None:
    before = "from . import limits\n" + _fn("return t[: limits.FIRST]", args="t")
    after = before.replace("limits.FIRST", "limits.SECOND")
    assert (1, "O") in refused(before, after)


def test_text_cut_unchanged_import_keeps_its_key_when_another_name_joins() -> None:
    before = "from limits import SHOWN\n" + _fn("return t[:SHOWN]", args="t")
    assert refused(before, before.replace("SHOWN\n", "SHOWN, other\n", 1)) == []


def test_text_cut_imported_border_on_its_own_line_is_refused() -> None:
    before = (
        "from limits import FIRST, SECOND\n"
        "def f(text):\n    return text[\n        :\n        FIRST\n    ]\n"
    )
    assert refused(before, before.replace("        FIRST", "        SECOND"))


def test_text_cut_known_limit_number_raised_in_the_other_file_is_not_seen() -> None:
    """The other file is never opened: only the slice stays listed, and may not be copied."""
    user = "from limits import SHOWN\n" + _fn("return t[:SHOWN]", args="t")
    raised = user  # limits.SHOWN went from 300 to 500; this file is unchanged.
    assert refused(user, raised) == []
    assert refused(user, user + "def g(t):\n    return t[:SHOWN]\n")


def test_text_cut_second_identical_slice_that_became_written_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = (
        "if FLAG:\n    def f(t, n=300):\n        return t[:n]\n"
        "else:\n    def f(t, n):\n        return t[:n]\n"
    )
    monkeypatch.chdir(tmp_path)
    write(tmp_path, SOURCE_PATH, base)
    write_list(tmp_path)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, base.replace("t, n):", "t, n=300):"))
    write_list(tmp_path)
    assert check_all("HEAD") == 1


def test_text_cut_equal_statements_count_each_finding_at_the_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _fn("return t[:n]", args="t, n=300") + _fn("return t[:n]", args="t, n")
    monkeypatch.chdir(tmp_path)
    write(tmp_path, SOURCE_PATH, base)
    write_list(tmp_path)
    commit_all(tmp_path)
    assert check_all("HEAD") == 0
    write(tmp_path, SOURCE_PATH, base.replace("t, n):", "t, n=300):"))
    write_list(tmp_path)
    assert check_all("HEAD") == 1


def _entries(root: Path) -> list[str]:
    text = (root / BASELINE_PATH).read_text(encoding="utf-8")
    head, marker, body = text.partition("entries:\n")
    assert marker
    blocks = ["  - " + block for block in body.split("  - ") if block.strip()]
    return [head + marker, *blocks]


def test_text_cut_base_proof_rejects_the_slice_and_the_declaration_each(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = _fn("return text[:shown]", args="text, shown")
    after = _fn("return text[:shown]", args="text, shown=300")
    monkeypatch.chdir(tmp_path)
    write(tmp_path, SOURCE_PATH, before)
    write_list(tmp_path)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, after)
    write_list(tmp_path)
    header, *blocks = _entries(tmp_path)
    assert len(blocks) == 2
    for block in blocks:
        write(tmp_path, BASELINE_PATH, header + block)
        stage_all(tmp_path)
        capsys.readouterr()
        assert runtime.main(["--all", "--baseline", BASELINE_PATH, "--base", "HEAD"])
        out = capsys.readouterr().out
        assert "1 added baseline" in out, out


def test_text_cut_base_without_a_list_takes_in_an_old_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    write(tmp_path, SOURCE_PATH, _fn("return t[: 300 - 3]", args="t"))
    commit_all(tmp_path)
    write_list(tmp_path)
    assert check_all("HEAD") == 0


def test_text_cut_base_without_a_list_refuses_a_new_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    write(tmp_path, SOURCE_PATH, _fn("return t[: 300 - 3]", args="t"))
    commit_all(tmp_path)
    write(
        tmp_path,
        SOURCE_PATH,
        _fn("return t[: 300 - 3]", args="t") + _fn("return t[: 500 - 3]", args="t"),
    )
    write_list(tmp_path)
    assert check_all("HEAD") == 1


def test_text_cut_two_constants_of_one_statement_are_both_findings() -> None:
    source = "ERRORS, CHARS = 20, 400\n" + _fn(
        "return [e[:CHARS] for e in errors[:ERRORS]]", args="errors"
    )
    assert [line for line, _family in places(source)].count(1) == 2
