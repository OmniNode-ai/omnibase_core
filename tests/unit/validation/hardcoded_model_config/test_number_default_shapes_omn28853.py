# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Number defaults of options, fields and parameters are refused (OMN-28853 AC1)."""

from __future__ import annotations

import pytest

from .cut_support import findings, places, refused

pytestmark = pytest.mark.unit

# The option forms this repository and omnimarket really use: argparse
# ``add_argument("--name", default=N)`` (omnibase_core and omnimarket) and click
# ``@click.option("--name", default=N)`` (omnimarket). Neither repository uses
# typer, so no typer form is judged.
CONTRACT_PATH = "src/pkg/nodes/node_demo_effect/contract.yaml"


def test_default_shapes_command_option_argparse_is_refused() -> None:
    source = 'parser.add_argument("--timeout-s", type=float, default=60.0)\n'
    assert places(source) == [(1, "O")]


def test_default_shapes_command_option_click_is_refused() -> None:
    source = '@click.option("--max-workers", default=4)\ndef run():\n    pass\n'
    assert places(source) == [(1, "O")]


def test_default_shapes_option_name_on_another_line_than_the_default() -> None:
    source = (
        "parser.add_argument(\n"
        '    "--timeout-s",\n'
        "    type=float,\n"
        "    default=60.0,\n"
        ")\n"
    )
    assert places(source) == [(4, "O")]


def test_default_shapes_option_dest_names_the_number() -> None:
    source = 'parser.add_argument("--t", dest="timeout_s", default=30.0)\n'
    assert places(source) == [(1, "O")]


def test_default_shapes_option_without_an_operating_name_passes() -> None:
    assert findings('parser.add_argument("--greeting", default="hi")\n') == []
    assert findings('parser.add_argument("--model", default="recorded")\n') == []


def test_default_shapes_field_through_a_named_constant_is_refused() -> None:
    source = (
        "DEFAULT_TIMEOUT_S = 60.0\n"
        "\n"
        "\n"
        "class Model:\n"
        "    timeout_s: float = DEFAULT_TIMEOUT_S\n"
    )
    assert {line for line, _family in places(source)} == {1, 5}
    # A changed value is refused: the constant's own place key names its value,
    # so the list written from the 60.0 text does not cover the 90.0 text.
    assert refused(source, source.replace("60.0", "90.0"))


def test_default_shapes_field_through_field_default_factory_constant() -> None:
    source = (
        "MAX_ITEMS = 500\n"
        "\n"
        "\n"
        "class Model:\n"
        "    max_items: int = Field(default_factory=lambda: MAX_ITEMS)\n"
    )
    assert (5, "O") in places(source)


def test_default_shapes_parameter_through_a_named_constant_is_refused() -> None:
    source = (
        "RETRY_LIMIT = 3\n"
        "\n"
        "\n"
        "def call(retry_limit: int = RETRY_LIMIT):\n"
        "    return retry_limit\n"
    )
    assert {line for line, _family in places(source)} == {1, 4}


@pytest.mark.parametrize(
    "source",
    [
        "def call(retry: int = 0):\n    return retry\n",
        'parser.add_argument("--retries", type=int, default=0)\n',
        'parser.add_argument("--retries", type=int, default=1)\n',
        "class Model:\n    retry_delay_s: float = 0\n",
        'parser.add_argument("--page-size", type=int, default=1)\n',
    ],
)
def test_default_shapes_zero_and_one_are_refused(source: str) -> None:
    assert places(source)


def test_default_shapes_fixed_fact_bits_in_a_byte_passes() -> None:
    source = (
        "BITS_PER_BYTE = 8\n"
        "\n"
        "\n"
        "def chunk(data, bits_per_chunk: int = BITS_PER_BYTE):\n"
        "    return data\n"
    )
    assert findings(source) == []


def test_default_shapes_fixed_fact_http_code_passes() -> None:
    source = 'parser.add_argument("--response-code", type=int, default=200)\n'
    assert findings(source) == []
    moved = (
        "HTTP_OK = 200\n"
        "\n"
        "\n"
        'parser.add_argument("--status-code", type=int, default=HTTP_OK)\n'
    )
    assert findings(moved) == []


def test_default_shapes_operating_number_is_still_refused_beside_fixed_facts() -> None:
    source = (
        "BITS_PER_BYTE = 8\n"
        "PAGE_SIZE = 25\n"
        "\n"
        "\n"
        "def render(page_size: int = PAGE_SIZE, bits: int = BITS_PER_BYTE):\n"
        "    return page_size\n"
    )
    assert {line for line, _family in places(source)} == {2, 5}


def test_default_shapes_changed_option_default_is_refused_after_the_list() -> None:
    before = 'parser.add_argument("--timeout-s", type=float, default=60.0)\n'
    after = 'parser.add_argument("--timeout-s", type=float, default=600.0)\n'
    assert refused(before, after) == [(1, "O")]
