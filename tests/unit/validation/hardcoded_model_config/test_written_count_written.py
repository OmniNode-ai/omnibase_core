# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A count that can be worked out from its own file is written (OMN-28658 AC2)."""

from __future__ import annotations

import pytest

from .cut_support import findings, places, refused

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "source",
    [
        'def f(client, url):\n    return client.get(url, params={"per_page": 100})\n',
        'PARAMS = {"page_size": 100}\n',
        'PARAMS = {"top_k": 3 * 2}\n',
        'PARAMS = {"limit": 100 - used}\n',
        'def f(cfg):\n    return cfg.get("per_page", 100)\n',
        "def f(api):\n    return api(per_page=100 - 1)\n",
        "def f(api, size=100):\n    return api(rows=size)\n",
        "def f(cfg):\n    rows = cfg.limit or 50\n",
        "def f(cfg):\n    rows = 50 if cfg else 20\n",
        'def f(cfg):\n    rows = cfg.get("shown", 50)\n',
        'import os\n\ncount = int(os.getenv("SHOWN", "50"))\n',
        "rows = min(total, 50)\n",
        "from limits import PAGE\n\nPARAMS = {'per_page': PAGE}\n",
        "from limits import ROWS\n\n\ndef f(api):\n    return api(rows=ROWS)\n",
        "def f(row):\n    row['per_page'] = 100\n",
    ],
)
def test_written_count_in_any_written_form_is_refused(source: str) -> None:
    assert places(source)
    assert {family for _line, family in places(source)} == {"O"}


@pytest.mark.parametrize(
    "source",
    [
        'RESULT = {"count": 3}\n',
        'RESULT = {"rows": 3, "items": 4, "page": 1, "first": 2, "last": 9}\n',
        'RESULT = {"max_processing_time_ms": 12}\n',
        'def f(cfg):\n    return cfg.get("max_wait_seconds", 120)\n',
        'def f(cfg):\n    return cfg.get("count", 5)\n',
        'PARAMS = {"per_page": None}\n',
        'def f(n):\n    return {"per_page": n}\n',
        "def f(rows_read):\n    rows = len(rows_read) - 1\n",
        "def f(a, b):\n    count = min(a, b)\n",
        "def f(n):\n    count = max(3, n)\n",
    ],
)
def test_written_count_fact_or_read_value_passes(source: str) -> None:
    assert findings(source) == []


def test_written_count_constant_on_another_line_is_a_finding_there() -> None:
    source = "SHOWN = 50\n\n\ndef f(api):\n    return api(rows=SHOWN)\n"
    assert {line for line, _family in places(source)} == {1, 5}


def test_written_count_import_binding_is_part_of_the_key() -> None:
    before = "from limits import FIRST as PAGE\n\nrows = PAGE\n"
    assert refused(before, before.replace("FIRST", "SECOND")) == [(1, "O")]
