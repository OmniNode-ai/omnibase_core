# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""One contract default of ``contracts/parameter_defaults.yaml`` (OMN-28041)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ModelContractParameterDefault(BaseModel):
    """A parameter's contract default: a ``${env.NAME:default}`` reference and what it bounds."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    value: str = Field(
        min_length=1,
        description="The ${env.NAME:default} reference: the store sets NAME, the text after the colon is the default",
    )
    description: str = Field(min_length=1, description="What the parameter bounds")
