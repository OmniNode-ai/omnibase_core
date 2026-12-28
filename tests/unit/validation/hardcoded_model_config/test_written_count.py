# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A new written row count, item count, page size or pass mark is refused (AC2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from .cut_support import (
    BASELINE_PATH,
    SOURCE_PATH,
    check_all,
    commit_all,
    findings,
    git,
    places,
    refused,
    runtime,
    write,
    write_list,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "name",
    [
        "rows",
        "row_items",
        "count",
        "page",
        "first",
        "last",
        "top",
        "pass_mark",
        "score_floor",
        "pageWidth",
    ],
)
def test_written_count_parameter_and_field_default_are_refused(name: str) -> None:
    assert places(f"def f({name}=20):\n    pass\n") == [(1, "O")]
    field = f"class M:\n    {name}: int = Field(\n        default=20,\n    )\n"
    assert (3, "O") in places(field)
    positional = f"class M:\n    {name}: int = Field(20)\n"
    assert (2, "O") in places(positional)


@pytest.mark.parametrize(
    "source",
    [
        "def f(browser=20, account=20, lasting=20, topic=20):\n    pass\n",
        "def f(rows=None, count=0):\n    pass\n",
        "def f(rows=settings.rows):\n    pass\n",
        "class M:\n    rows: int = Field(ge=20)\n",
        "class M:\n    rows: int = Field(default=settings.rows)\n",
    ],
)
def test_written_count_leaves_facts_and_read_values_alone(source: str) -> None:
    assert findings(source) == []


def test_written_count_default_over_several_lines_stands_on_its_number_line() -> None:
    before = "class M:\n    rows: int = Field(\n        default=20,\n    )\n"
    assert refused(before, before.replace("20,", "8000,")) == [(3, "O")]
    signature = "def f(\n    rows: int = 20,\n):\n    pass\n"
    assert refused(signature, signature.replace("= 20", "= 8000")) == [(2, "O")]


def test_written_count_beside_an_unchanged_old_finding_is_refused() -> None:
    before = "class M:\n    max_rows: int = Field(\n        default=20,\n    )\n"
    assert places(before) == [(2, "O"), (3, "O")]
    assert refused(before, before.replace("20,", "8000,")) == [(3, "O")]


def test_written_count_two_findings_on_one_number_line_both_stand() -> None:
    assert places("def f(rows=20, page=30):\n    pass\n") == [(1, "O"), (1, "O")]
    assert places("def f(timeout=5, rows=20):\n    pass\n") == [(1, "O"), (1, "O")]


@pytest.mark.parametrize(
    "source",
    [
        "def f(max_rows=20):\n    pass\n",
        "class M:\n    page_size: int = Field(default=20)\n",
        "class M:\n    worker_count: int = Field(default=4)\n",
    ],
)
def test_written_count_already_named_by_todays_rule_is_one_finding(source: str) -> None:
    assert len(places(source)) == 1


def test_written_count_two_fields_cannot_exchange_their_defaults() -> None:
    def model(first: int, second: int) -> str:
        return (
            "class M:\n    rows: int = Field(\n"
            f"        default={first},\n    )\n"
            "    page: int = Field(\n"
            f"        default={second},\n    )\n"
        )

    assert refused(model(20, 8000), model(8000, 20)) == [(3, "O"), (6, "O")]


@pytest.mark.parametrize(
    "template",
    [
        "def a(rows={0}):\n    pass\n\n\ndef b(rows={1}):\n    pass\n",
        "class A:\n    rows: int = Field(default={0})\n\n\n"
        "class B:\n    rows: int = Field(default={1})\n",
    ],
)
def test_written_count_two_owners_cannot_exchange_their_numbers(
    template: str,
) -> None:
    assert len(refused(template.format(20, 8000), template.format(8000, 20))) == 2


def test_written_count_old_list_entry_does_not_cover_a_copied_number_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = (
        "class M:\n    rows: int = Field(\n        default=20,\n    )\n"
        "other(\n    8000,\n)\n"
    )
    monkeypatch.chdir(tmp_path)
    write(tmp_path, SOURCE_PATH, before)
    write_list(tmp_path)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, before.replace("default=20,", "8000,"))
    write_list(tmp_path)
    capsys.readouterr()
    assert check_all("HEAD") == 1
    assert "entries only leave" in capsys.readouterr().out


def test_written_count_renamed_field_is_refused_over_the_whole_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A rename leaves the number line alone: the staged run passes, --all refuses.

    The staged run judges added lines only, so it reports the finding as
    existing and exits 0; the whole-tree run of CI refuses it.
    """
    before = "class M:\n    shown: int = Field(\n        default=20,\n    )\n"
    monkeypatch.chdir(tmp_path)
    write(tmp_path, SOURCE_PATH, before)
    write_list(tmp_path)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, before.replace("shown", "rows"))
    git(tmp_path, "add", "-A")
    capsys.readouterr()
    assert runtime.main(["--baseline", BASELINE_PATH, SOURCE_PATH]) == 0
    assert "existing:" in capsys.readouterr().out
    assert check_all() == 1
    assert f"{SOURCE_PATH}:3: [O in SOURCE]" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("ROW_COUNT = 500\n", [(1, "O")]),
        ("PASS_MARK = 80\n", [(1, "O")]),
        ("PASS_MARK: float = 0.8\n", [(1, "O")]),
        ("rows = 20\n", [(1, "O")]),
        ("class C:\n    ITEM_COUNT = 500\n", [(2, "O")]),
        ("def f():\n    page = 3\n    return page\n", [(2, "O")]),
        (
            "class C:\n    def __init__(self):\n        self.row_count = 500\n",
            [(3, "O")],
        ),
        ("A, PASS_MARK = 1, 80\n", [(1, "O")]),
        ("run(rows=20)\n", [(1, "O")]),
        ("run(pass_mark=80)\n", [(1, "O")]),
        ("publisher_count=1\n", [(1, "O")]),
        ("run(\n    top=5,\n)\n", [(2, "O")]),
    ],
)
def test_written_count_as_constant_or_keyword_is_refused(
    source: str, expected: list[tuple[int, str]]
) -> None:
    assert places(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "ROW_COUNT = load_store_setting('row_count')\n",
        "run(rows=settings.rows)\n",
        "run(rows=0, first=True)\n",
        # A name that only holds the letters of such a word.
        "ARROW_WIDTH_CLASS = 3\nBROWSER_ID = 3\nCOUNTRY_CODE = 44\n",
        "TOPIC_ROWS_TABLE = 'row_counts'\n",
        # An enum value.
        "class Kind(IntEnum):\n    ROWS = 1\n    PASS_MARK = 2\n",
        "class Kind(int, enum.Enum):\n    COUNT = 2\n",
        # A counter, changed later, is no written limit.
        "def f(xs):\n    count = 1\n    for x in xs:\n        count += 1\n    return count\n",
        "page = 1\npage = next_page(page)\n",
        "class C:\n    def __init__(self):\n        self.count = 1\n\n"
        "    def add(self):\n        self.count += 1\n",
    ],
)
def test_written_count_leaves_read_values_names_and_counters_alone(
    source: str,
) -> None:
    assert findings(source) == []


def test_written_count_changed_constant_value_is_refused() -> None:
    assert refused("ROW_COUNT = 500\n", "ROW_COUNT = 5000\n") == [(1, "O")]
    assert refused("run(rows=20)\n", "run(rows=8000)\n") == [(1, "O")]


def test_written_count_constant_used_as_a_cut_is_one_finding_on_its_line() -> None:
    source = "ROW_COUNT = 500\n\n\ndef f(x):\n    return x[:ROW_COUNT]\n"
    assert places(source) == [(1, "O"), (5, "O")]


@pytest.mark.parametrize(
    "source",
    ["MAX_ROWS = 500\n", "run(timeout=5)\n", "run(page_size=20)\n"],
)
def test_written_count_name_of_todays_rule_stays_one_finding(source: str) -> None:
    assert len(places(source)) == 1


def test_written_count_on_a_module_budget_line_stays_one_finding() -> None:
    assert places("OUTPUT_ITEMS_BOUND = 12\n") == [(1, "B")]
