# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""A new operating number as a contract default is refused (OMN-28853 AC2)."""

from __future__ import annotations

import pytest

from .cut_support import findings, places, refused

pytestmark = pytest.mark.unit

CONTRACT_PATH = "src/pkg/nodes/node_demo_effect/contract.yaml"


def test_contract_default_refused_operational_number_in_a_contract() -> None:
    text = "defaults:\n  timeout_s: 60.0\n  max_workers: 4\n"
    assert places(text, CONTRACT_PATH) == [(2, "O"), (3, "O")]


def test_contract_default_refused_when_the_value_moved_there_from_python() -> None:
    # The same 60.0 stood in Python yesterday; a contract default holds it no
    # better. The settings store owns the value and the contract names the key.
    text = "defaults:\n  timeout_s: 60.0\n"
    assert places(text, CONTRACT_PATH) == [(2, "O")]
    nested = "node:\n  defaults:\n    retry_limit: 3\n"
    assert places(nested, CONTRACT_PATH) == [(3, "O")]


def test_contract_default_refused_a_changed_value_after_the_list() -> None:
    before = "defaults:\n  timeout_s: 60.0\n"
    after = "defaults:\n  timeout_s: 600.0\n"
    assert refused(before, after, CONTRACT_PATH) == [(2, "O")]


def test_contract_default_refused_keeps_a_format_fixed_length_apart_by_kind() -> None:
    # 64 hex characters of a sha256 digest: the format itself fixes the length,
    # so it is not an operating number. Its own kind passes.
    text = "fields:\n  content_sha256:\n    max_length: 64\n"
    assert findings(text, CONTRACT_PATH) == []
    text_hex = "fields:\n  commit_hex:\n    max_length: 40\n"
    assert findings(text_hex, CONTRACT_PATH) == []


def test_contract_default_refused_a_chosen_length_is_still_an_operating_number() -> None:
    text = "fields:\n  display_name:\n    max_length: 64\n"
    assert places(text, CONTRACT_PATH) == [(3, "O")]


def test_contract_default_refused_descriptions_and_versions_pass() -> None:
    text = (
        "version: 2\n"
        "description: waits up to 60 seconds\n"
        "topics:\n  - onex.evt.demo.v1\n"
    )
    assert findings(text, CONTRACT_PATH) == []


def test_contract_default_refused_source_files_are_not_contract_defaults() -> None:
    # The contract shape judges contract files; a python default keeps its own
    # kind (AC1) and a plain yaml of another kind is not a contract default.
    assert findings("timeout_s: 60.0\n", "src/pkg/config/settings.yaml") == []
