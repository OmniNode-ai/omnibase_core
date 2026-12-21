# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""ModelReadinessDimension — per-dimension readiness verdict with supporting evidence."""

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.enums.governance.enum_dogfood_status import EnumDogfoodStatus
from omnibase_core.models.configuration.model_contract_parameter_defaults import (
    contract_parameter_int,
)

_MAX_STRING_LENGTH = contract_parameter_int("max_string_length")


class ModelReadinessDimension(BaseModel):
    """Per-dimension readiness verdict with supporting evidence."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(..., description="Dimension name", max_length=_MAX_STRING_LENGTH)
    status: EnumDogfoodStatus = Field(..., description="PASS/WARN/FAIL/UNKNOWN verdict")
    evidence: str = Field(
        default="",
        description="Supporting evidence or failure reason",
        max_length=_MAX_STRING_LENGTH,
    )
