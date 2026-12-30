# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A new cut of a text or a list by a written number is refused (OMN-28658 AC1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omnibase_core.validation.checker_hardcoded_model_literals import scan_literals

from .cut_support import (
    BASELINE_PATH,
    SOURCE_PATH,
    check_all,
    commit_all,
    findings,
    git,
    handler,
    places,
    refused,
    runtime,
    write,
    write_list,
)

pytestmark = pytest.mark.unit


def _fn(*body: str, args: str = "") -> str:
    return "\n".join([f"def f({args}):", *(f"    {line}" for line in body)]) + "\n"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (_fn("return reason[:300]"), [(2, "O")]),
        (_fn("return text[-300:]"), [(2, "O")]),
        (_fn("return done.stderr[-300:]"), [(2, "O")]),
        ("N = 8000\n" + _fn("return text[:N]"), [(1, "O"), (3, "O")]),
        (_fn('return f"{x[:80]}"'), [(2, "O")]),
        (_fn("return x[10:500]"), [(2, "O")]),
        (_fn("return x[:300] if preview else x[300:]"), [(2, "O")]),
        (_fn("return x[:300] or x[300:]"), [(2, "O")]),
        (_fn("return stderr[-300:-1]"), [(2, "O")]),
        (_fn("return text[-300:80]"), [(2, "O"), (2, "O")]),
        (_fn("return active_child_ids[:5]"), [(2, "O")]),
        (_fn("return ids[:6], active_child_ids[:5]"), [(2, "O"), (2, "O")]),
        (_fn("show(reasons[:1])"), [(2, "O")]),
        (_fn("kept = reasons[:1]"), [(2, "O")]),
        (
            _fn("if preview:", "    return text[:300]", "return text[300:]"),
            [(3, "O")],
        ),
        (_fn("a, b = read()[:2], read()[2:]"), [(2, "O")]),
        (_fn("publish(x[:300], has_more=bool(x[300:]))"), [(2, "O")]),
        (
            _fn("return arg[:200]") + "def g(arg):\n    return arg[200:]\n",
            [(2, "O")],
        ),
        ("N = 300\n" + _fn("return text[-N:]"), [(1, "O"), (3, "O")]),
        ("N: int = 300\n" + _fn("return text[-N:]"), [(1, "O"), (3, "O")]),
        ("N = -300\n" + _fn("return text[N:]"), [(1, "O"), (3, "O")]),
        (_fn("return reason_id_text[:300]"), [(2, "O")]),
        (_fn("return sorted(shas)[:5]"), [(2, "O")]),
        (_fn("return s[:300] == 'abc'"), [(2, "O")]),
        (
            _fn("return publish(", "    reason[", "        :300", "    ]", ")"),
            [(4, "O")],
        ),
    ],
)
def test_text_cut_by_a_written_number_is_refused(
    source: str, expected: list[tuple[int, str]]
) -> None:
    assert places(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        _fn("return sha[:12]"),
        _fn("return head_sha.strip()[:12]"),
        _fn("return (pr.head_sha or '')[:12]"),
        _fn("return row['commit_sha'][:12]"),
        _fn("return d.get('head_sha', '')[:12]"),
        _fn("return str(run_id)[:8]"),
        _fn("return x.hexdigest()[:16]"),
        _fn("return uuid4().hex[:8]"),
        _fn("return created_at.isoformat()[:19]"),
        _fn("return s[:1] == '-'"),
        _fn("return s[:1].upper()"),
        _fn("if s[:1]:", "    return 1"),
        _fn("return not s[-1:]"),
        _fn("return x[:limit]", args="x, limit"),
        _fn("return x[:settings.shown_chars]"),
        _fn("return x[:load_store_setting('shown_chars')]"),
        _fn("return x[2:]"),
        _fn("return x[:-1]"),
        _fn("return tokens[:2] == ['uv', 'run']"),
        _fn("return names[:3] != ('a', 'b', 'c')"),
        _fn("a, b = arg[:2], arg[2:]"),
        _fn("return cfg.arg[:2], cfg.arg[2:]"),
        "N = 300\n" + _fn("return x[:N]", args="x, N"),
        "N = 300\n" + _fn("N = read()", "return x[:N]"),
        "N = 300\n" + _fn("return [x[:N] for N in widths]"),
        _fn("N = 300") + "def g(x):\n    return x[:N]\n",
        _fn("return x[::2]"),
    ],
)
def test_text_cut_that_is_not_a_limit_passes(source: str) -> None:
    assert findings(source) == []


def test_text_cut_finding_on_the_constant_line_when_the_constant_changes() -> None:
    before = "N = 300\n" + _fn("return x[:N]")
    assert refused(before, before.replace("300", "8000")) == [(1, "O")]


def test_text_cut_of_a_call_over_several_lines_stands_on_the_border_line() -> None:
    before = _fn("return publish(", "    reason[:300],", "    other,", ")")
    after = before.replace(":300]", ":8000]")
    assert refused(before, after) == [(3, "O")]


@pytest.mark.parametrize("border", ["-300", "80"])
def test_text_cut_borders_are_judged_each_on_its_own(border: str) -> None:
    before = _fn("return text[-300:80]")
    after = before.replace(border, border + "0")
    assert (2, "O") in refused(before, after)


def test_text_cut_numbers_exchanged_between_arms_are_refused() -> None:
    before = _fn("if a:", "    return x[:80]", "else:", "    return x[:500]")
    after = _fn("if a:", "    return x[:500]", "else:", "    return x[:80]")
    assert refused(before, after) == [(3, "O"), (5, "O")]


def test_text_cut_numbers_exchanged_between_two_uses_are_refused() -> None:
    before = _fn("message(reason[:500])", "digest_of(reason[:80])")
    after = _fn("message(reason[:80])", "digest_of(reason[:500])")
    assert refused(before, after) == [(2, "O"), (3, "O")]


def test_text_cut_in_a_compound_header_keys_the_header_not_the_body() -> None:
    before = _fn("if records[:300]:", "    handle(records)")
    assert refused(before, _fn("if records[:300]:", "    handle(records, 1)")) == []
    assert refused(before, before.replace("300", "301")) == [(2, "O")]


@pytest.mark.parametrize(
    "after",
    [
        _fn("other()", "return x[:300]"),
        _fn("return x[", "    :300", "]"),
        "\n\n" + _fn("return x[:300]"),
    ],
)
def test_text_cut_moved_or_reflowed_in_one_owner_keeps_its_key(after: str) -> None:
    assert refused(_fn("return x[:300]"), after) == []


@pytest.mark.parametrize(
    "after",
    [
        _fn("return x[:300]").replace("def f", "def g"),
        _fn("try:", "    return x[:300]", "except ValueError:", "    pass"),
        _fn("for x in rows:", "    return x[:300]"),
        _fn("with lock:", "    return x[:300]"),
    ],
)
def test_text_cut_under_another_owner_is_a_new_finding(after: str) -> None:
    assert len(refused(_fn("return x[:300]"), after)) == 1


def test_text_cut_known_limit_equal_statements_change_places_unseen() -> None:
    """Known limit, by name: both numbers are on the list already."""
    before = _fn("x = v[:80]", "use(x)", "x = v[:500]", "use(x)")
    after = _fn("x = v[:500]", "use(x)", "x = v[:80]", "use(x)")
    assert refused(before, after) == []


@pytest.mark.parametrize(
    "remark", ["#" + " onex-" + "allow-internal-ip", "#" + " cut-" + "ok: shown"]
)
def test_text_cut_no_remark_switches_it_off(remark: str) -> None:
    assert places(_fn(f"return x[:300]  {remark}")) == [(2, "O")]


def test_text_cut_and_an_old_budget_finding_on_one_line_both_stand() -> None:
    source = "MAX_SHOWN = names[:3]\nDEFAULT_SHOWN = 30\n" + _fn(
        "return x[:DEFAULT_SHOWN]"
    )
    assert places(source) == [(1, "O"), (2, "O"), (2, "B"), (4, "O")]


def test_text_cut_leaves_the_key_of_todays_findings_alone() -> None:
    finding = findings("POLL_TIMEOUT_MS = 5000\n")[0]
    assert (
        finding.content_sha1
        == findings("x = 1\nPOLL_TIMEOUT_MS = 5000\n")[0].content_sha1
    )


def test_text_cut_scan_literals_keeps_its_three_part_result() -> None:
    rules = handler()._literals
    assert rules is not None
    hits = scan_literals(SOURCE_PATH, _fn("return a[:300], b[:400]"), rules)
    assert [len(hit) for hit in hits] == [3, 3]
    assert [(line, family) for line, family, _ in hits] == [(2, "O"), (2, "O")]


@pytest.mark.parametrize("path", ["tools/run.sh", ".github/workflows/ci.yml"])
@pytest.mark.parametrize("command", ["head -c 300", "tail -c 300"])
def test_text_cut_in_a_shell_or_workflow_line_is_refused(
    path: str, command: str
) -> None:
    assert places(f"run: cat log | {command}\n", path) == [(1, "O")]


def test_text_cut_tail_from_a_byte_offset_passes() -> None:
    assert findings("cat log | tail -c +300\n", "tools/run.sh") == []


def _repo(root: Path, text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    write(root, SOURCE_PATH, text)


def test_text_cut_first_list_accepts_only_the_cut_that_stood_at_the_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo(tmp_path, _fn("return old[:300]"), monkeypatch)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, _fn("return old[:300]", "return new[:400]"))
    write_list(tmp_path)
    capsys.readouterr()
    assert check_all("HEAD") == 1
    out = capsys.readouterr().out
    assert "1 added baseline entr" in out
    assert "family=O" in out


def test_text_cut_first_list_counts_each_occurrence_at_the_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo(tmp_path, _fn("x = v[:300]"), monkeypatch)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, _fn("x = v[:300]", "x = v[:300]"))
    write_list(tmp_path)
    capsys.readouterr()
    assert check_all("HEAD") == 1
    assert "2 added baseline entr" in capsys.readouterr().out


def test_text_cut_growth_beside_a_listed_occurrence_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo(tmp_path, _fn("x = v[:300]"), monkeypatch)
    write_list(tmp_path)
    commit_all(tmp_path)
    assert check_all("HEAD") == 0
    write(tmp_path, SOURCE_PATH, _fn("x = v[:300]", "x = v[:300]"))
    write_list(tmp_path)
    capsys.readouterr()
    assert check_all("HEAD") == 1
    assert "added baseline entr" in capsys.readouterr().out


def test_text_cut_number_changed_without_the_list_is_refused_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo(tmp_path, "N = 300\n" + _fn("return x[:N]"), monkeypatch)
    write_list(tmp_path)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, "N = 8000\n" + _fn("return x[:N]"))
    git(tmp_path, "add", "-A")
    capsys.readouterr()
    assert runtime.main(["--baseline", BASELINE_PATH, SOURCE_PATH]) == 1
    assert f"{SOURCE_PATH}:1: [O in SOURCE]" in capsys.readouterr().out


def test_text_cut_growth_needs_a_finding_at_the_base_not_an_equal_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An equal line in prose at the base is not a finding there, so it admits none."""
    _repo(tmp_path, '"""\n    timeout=30,\n"""\n', monkeypatch)
    write_list(tmp_path)
    commit_all(tmp_path)
    write(tmp_path, SOURCE_PATH, "call(\n    timeout=30,\n)\n")
    write_list(tmp_path)
    capsys.readouterr()
    assert check_all("HEAD") == 1
    assert "1 added baseline entr" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (_fn("n = 300", "return x[:n]", args="x"), [(2, "O"), (3, "O")]),
        (_fn("if a:", "    n = 300", "    return x[:n]"), [(3, "O"), (4, "O")]),
        (
            "class C:\n    N = 300\n\n    def f(self, x):\n        return x[:self.N]\n",
            [(2, "O"), (5, "O")],
        ),
        (
            "class C:\n    N = 300\n\n    @classmethod\n    def f(cls, x):\n"
            "        return x[:cls.N]\n",
            [(2, "O"), (6, "O")],
        ),
        (
            "class C:\n    N = 300\n\n\ndef f(x):\n    return x[-C.N:]\n",
            [(2, "O"), (6, "O")],
        ),
        (
            "class C:\n    N = 300\n    SHOWN = TEXT[:N]\n",
            [(2, "O"), (3, "O")],
        ),
        (
            "class B:\n    N = 300\n\n\nclass C(B):\n    def f(self, x):\n"
            "        return x[:type(self).N]\n",
            [(2, "O"), (7, "O")],
        ),
        (
            "class C:\n    def __init__(self):\n        self.width = 300\n\n"
            "    def f(self, x):\n        return x[:self.width]\n",
            [(3, "O"), (6, "O")],
        ),
        (
            _fn("n = 300", "def g(x):", "    return x[:n]", "return g"),
            [(2, "O"), (4, "O")],
        ),
        ("if FAST:\n    N = 300\n" + _fn("return x[:N]"), [(2, "O"), (4, "O")]),
        ("A, N = 1, 300\n" + _fn("return x[:N]"), [(1, "O"), (3, "O")]),
        ("N = 20\n" + _fn("N = 300", "return x[:N]"), [(3, "O"), (4, "O")]),
    ],
)
def test_text_cut_through_a_constant_in_any_place_is_refused(
    source: str, expected: list[tuple[int, str]]
) -> None:
    assert places(source) == expected


def test_text_cut_nearest_constant_is_the_one_judged() -> None:
    source = "N = 20\n" + _fn("N = 300", "return x[:N]")
    assert sorted(f.matched_text for f in findings(source)) == [
        "cut [:300]",
        "cut border N = 300",
    ]


@pytest.mark.parametrize(
    "source",
    [
        _fn("n = load_store_setting('shown_chars')", "return x[:n]", args="x"),
        "class C:\n    N = load_store_setting('n')\n\n    def f(self, x):\n"
        "        return x[:self.N]\n",
        # A class constant used for something that is no cut.
        "class C:\n    N = 300\n\n    def f(self, x):\n        return range(self.N), x[self.N]\n",
        # An identifier width, in a class and in a function.
        "class C:\n    WIDTH = 12\n\n    def f(self, sha):\n        return sha[:self.WIDTH]\n",
        _fn("width = 12", "return head_sha[:width]", args="head_sha"),
        # A method does not see a class body name by its bare name.
        "class C:\n    N = 300\n\n    def f(self, x):\n        return x[:N]\n",
        # A local name that is not a written number hides the constant.
        "N = 300\n" + _fn("N = read()", "return x[:N]"),
        # A method does not see a class body name without self.
        "class C:\n    N = 300\n\n    def f(self, x, N):\n        return x[:N]\n",
        # A constant changed later is not followed.
        "N = 300\nN = read()\n" + _fn("return x[:N]"),
        "N = 300\nN += step\n" + _fn("return x[:N]"),
        "N = 300\nN = 500\n" + _fn("return x[:N]"),
        "N = 300\n" + _fn("global N", "N = read()") + "def g(x):\n    return x[:N]\n",
        _fn("n = 300", "for row in rows:", "    n += 1", "return x[:n]"),
        "class C:\n    N = 300\n\n    def g(self):\n        self.N = read()\n\n"
        "    def f(self, x):\n        return x[:self.N]\n",
        "class C:\n    N = 300\n\n\nC.N = read()\n\n\ndef f(x):\n    return x[:C.N]\n",
        # Another object's attribute is not this module's constant.
        "class C:\n    N = 300\n\n\ndef f(x, cfg):\n    return x[:cfg.N]\n",
    ],
)
def test_text_cut_through_a_name_that_is_no_written_constant_passes(
    source: str,
) -> None:
    assert findings(source) == []


@pytest.mark.parametrize(
    "source",
    [
        _fn("return t[:300], t[900:]"),
        _fn("a, b = t[:300], t[900:]"),
        # A split kept under one name is not the two-name form.
        _fn("pair = (t[:300], t[300:])"),
        # Nor is a split handed to a call.
        _fn("publish((t[:300], t[300:]))"),
    ],
)
def test_text_cut_unequal_borders_of_a_split_are_refused(source: str) -> None:
    assert places(source) == [(2, "O")]


@pytest.mark.parametrize(
    "source",
    [
        _fn("x[:300] = rows"),
        _fn("del x[:300]"),
        _fn("del x[-300:]"),
        _fn("x[:300] += rows"),
    ],
)
def test_text_cut_slice_assignment_and_deletion_are_no_cut(source: str) -> None:
    assert findings(source) == []
