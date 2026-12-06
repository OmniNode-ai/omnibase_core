# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""ModelContractDeliveredBy: a criterion bound as delivered by another change.

OMN-26934. The criteria-drift check refuses a change unless every live criterion
of its ticket is bound in that change's contract, so a slice of a
multi-repository ticket could never pass honestly. A ``dod_evidence`` item
carries ``delivered_by`` entries naming a criterion and the change
(``[owner/]repo#n``) that delivers it. The entry claims the criterion without
proving it; the verifier (omnimarket ``node_dod_verify``) holds the Done write
until each named change is merged.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_AC_LABEL_RE = re.compile(r"^(AC|DOD)[-_ .]?(\d+)([a-zA-Z]?)$", re.IGNORECASE)
# Shared with ModelTicketContract.delivers (OMN-26961): one label rule.
AC_LABEL_RE = _AC_LABEL_RE
_CHANGE_RE = re.compile(r"^(?:[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+#[1-9][0-9]*$")


class ModelContractDeliveredBy(BaseModel):
    """One criterion and the change that delivers it."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    label: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="The acceptance-criterion label (`AC2`) the change delivers.",
    )
    change: str = Field(
        ...,
        min_length=3,
        max_length=200,
        description="The delivering change as `[owner/]repo#n`.",
    )

    @field_validator("label")
    @classmethod
    def _label_shape(cls, value: str) -> str:
        if not _AC_LABEL_RE.match(value.strip()):
            msg = f"delivered_by label {value!r} is not an acceptance-criterion label"
            raise ValueError(msg)
        return value.strip()

    @field_validator("change")
    @classmethod
    def _change_shape(cls, value: str) -> str:
        text = value.strip()
        if not _CHANGE_RE.match(text):
            msg = f"delivered_by change {value!r} is not `[owner/]repo#n`"
            raise ValueError(msg)
        return text


__all__ = ["AC_LABEL_RE", "ModelContractDeliveredBy"]
