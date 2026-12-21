# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""ModelDayCloseRisk — risk entry in daily close report."""

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.models.configuration.model_contract_parameter_defaults import (
    contract_parameter_int,
)

_MAX_STRING_LENGTH = contract_parameter_int("max_string_length")


class ModelDayCloseRisk(BaseModel):
    """Risk entry in daily close report."""

    model_config = ConfigDict(frozen=True)

    risk: str = Field(
        ..., description="Short risk description", max_length=_MAX_STRING_LENGTH
    )
    mitigation: str = Field(
        ..., description="Short mitigation description", max_length=_MAX_STRING_LENGTH
    )
