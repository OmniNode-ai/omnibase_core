# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""OMN-26783 AC1: ``criterion_hash`` is read as bare hex or ``sha256:<64hex>``.

Core's detect-secrets hook flags a bare 64-hex digest, so a contract must be
able to carry ``sha256:<64hex>``. Every reader compares on the bare digest;
bare-hex contracts keep working unchanged.
"""

from __future__ import annotations

import hashlib

import pytest
from pydantic import ValidationError

from omnibase_core.models.ticket.model_ac_binding import ModelAcBinding
from omnibase_core.nodes.node_done_write_receipt_gate_compute.handler_done_write_receipt_gate import (
    ac_binding_gap,
    criterion_pin_hash,
    pinned_criterion_hashes,
)

pytestmark = pytest.mark.unit

_CRITERION = "AC1: the thing works"
_DESCRIPTION = f"Acceptance criteria:\n\n* {_CRITERION}\n"
_BARE = criterion_pin_hash(_CRITERION)
_PREFIXED = f"sha256:{_BARE}"


def _verdict(pin: str) -> dict[str, object]:
    return {
        "checks": [
            {
                "status": "verified",
                "binds_ac": ["AC1"],
                "proof_class": "merge-state",
                "ac_binding_hashes": {"AC1": pin},
            }
        ]
    }


def _binding(value: str) -> ModelAcBinding:
    return ModelAcBinding(label="AC1", criterion_hash=value)


def test_binding_accepts_bare_hex() -> None:
    assert _binding(_BARE).criterion_hash == _BARE


def test_binding_accepts_prefixed_and_stores_the_bare_digest() -> None:
    assert _binding(_PREFIXED).criterion_hash == _BARE


@pytest.mark.parametrize(
    "bad",
    [
        "sha256:" + "a" * 63,
        "md5:" + "a" * 64,
        "sha256:sha256:" + "a" * 64,
        "SHA256:" + "A" * 64,
        "",
    ],
)
def test_binding_still_refuses_a_malformed_hash(bad: str) -> None:
    with pytest.raises(ValidationError):
        _binding(bad)


def test_pinned_hashes_normalise_prefixed_to_bare() -> None:
    assert pinned_criterion_hashes(_verdict(_PREFIXED)) == {"AC1": (_BARE,)}
    assert pinned_criterion_hashes(_verdict(_BARE)) == {"AC1": (_BARE,)}


def test_closer_accepts_a_prefixed_pin_for_the_current_text() -> None:
    reason, unbound, _ = ac_binding_gap(_DESCRIPTION, _verdict(_PREFIXED), "OMN-1")
    assert not reason
    assert not unbound


def test_closer_still_rejects_a_stale_prefixed_pin() -> None:
    stale = "sha256:" + hashlib.sha256(b"old text").hexdigest()
    reason, unbound, _ = ac_binding_gap(_DESCRIPTION, _verdict(stale), "OMN-1")
    assert reason
    assert unbound
