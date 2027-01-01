# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""ModelDirectModelCallExemption: one site policy.yaml names as exempt (OMN-20295)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from omnibase_core.enums.enum_direct_model_call_exemption_reason import (
    EnumDirectModelCallExemptionReason,
)
from omnibase_core.enums.enum_direct_model_call_kind import EnumDirectModelCallKind

__all__ = ["ModelDirectModelCallExemption"]

_GLOB_CHARACTERS = ("*", "?", "[")
_OUTSIDE_PRODUCT_ROOTS = ("benchmarks", "experiments", "scripts")


class ModelDirectModelCallExemption(BaseModel):
    """One file, symbol and sink, and how many sites of it are exempt."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    path: str = Field(description="Repository-relative file; never a folder or glob")
    kind: EnumDirectModelCallKind = Field(description="Site kind")
    symbol: str = Field(min_length=1, description="Enclosing symbol")
    target: str = Field(min_length=1, description="What is called")
    count: int = Field(ge=1, description="Number of sites covered; no more")
    reason: EnumDirectModelCallExemptionReason = Field(description="Why it is exempt")

    @model_validator(mode="after")
    def _names_one_file_allowed_for_its_reason(self) -> ModelDirectModelCallExemption:
        if any(c in self.path for c in _GLOB_CHARACTERS) or self.path.endswith("/"):
            raise PydanticCustomError(
                "exemption_path",
                "{path}: an exemption names one file",
                {"path": self.path},
            )
        parts = self.path.split("/")
        stubbed = self.reason is EnumDirectModelCallExemptionReason.STUBBED_TEST
        if stubbed != ("tests" in parts[:-1]):
            raise PydanticCustomError(
                "exemption_path",
                "{path}: a file under tests/ takes stubbed_test, and no other file does",
                {"path": self.path},
            )
        if (
            self.reason is EnumDirectModelCallExemptionReason.OUTSIDE_PRODUCT
            and parts[0] not in _OUTSIDE_PRODUCT_ROOTS
        ):
            raise PydanticCustomError(
                "exemption_path",
                "{path}: outside_product names a benchmark, experiment or script",
                {"path": self.path},
            )
        return self
