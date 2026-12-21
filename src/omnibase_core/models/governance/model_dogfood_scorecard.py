# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""ModelDogfoodScorecard — platform dogfood scorecard, a single timestamped health snapshot."""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from omnibase_core.enums.governance.enum_dogfood_status import EnumDogfoodStatus
from omnibase_core.models.configuration.model_contract_parameter_defaults import (
    contract_parameter_int,
)
from omnibase_core.models.governance.model_delegation_health import (
    ModelDelegationHealth,
)
from omnibase_core.models.governance.model_dogfood_regression import (
    ModelDogfoodRegression,
)
from omnibase_core.models.governance.model_endpoint_health import ModelEndpointHealth
from omnibase_core.models.governance.model_golden_chain_health import (
    ModelGoldenChainHealth,
)
from omnibase_core.models.governance.model_infrastructure_health import (
    ModelInfrastructureHealth,
)
from omnibase_core.models.governance.model_readiness_dimension import (
    ModelReadinessDimension,
)

_MAX_STRING_LENGTH = contract_parameter_int("max_string_length")
_MAX_LIST_ITEMS = 500
_SEMVER_PATTERN = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)

__all__ = [
    "ModelDogfoodScorecard",
    "ModelDelegationHealth",
    "ModelDogfoodRegression",
    "ModelEndpointHealth",
    "ModelGoldenChainHealth",
    "ModelInfrastructureHealth",
    "ModelReadinessDimension",
]


class ModelDogfoodScorecard(BaseModel):
    """Platform dogfood scorecard — a single timestamped health snapshot."""

    model_config = ConfigDict(frozen=True)

    # boundary-ok: wire type serialized to YAML/JSON at scorecard boundary
    schema_version: str = Field(
        default="1.0.0", description="Scorecard schema version (SemVer)"
    )
    captured_at: str = Field(
        ...,
        description="ISO 8601 timestamp when this scorecard was captured",
        max_length=40,
    )
    run_id: str = Field(
        ...,
        description="Unique identifier for this scorecard run",
        max_length=_MAX_STRING_LENGTH,
    )
    readiness_dimensions: tuple[ModelReadinessDimension, ...] = Field(
        default_factory=tuple, max_length=_MAX_LIST_ITEMS
    )
    golden_chains: tuple[ModelGoldenChainHealth, ...] = Field(
        default_factory=tuple, max_length=_MAX_LIST_ITEMS
    )
    endpoints: tuple[ModelEndpointHealth, ...] = Field(
        default_factory=tuple, max_length=_MAX_LIST_ITEMS
    )
    delegation: ModelDelegationHealth | None = Field(default=None)
    infrastructure: ModelInfrastructureHealth | None = Field(default=None)
    regressions: tuple[ModelDogfoodRegression, ...] = Field(
        default_factory=tuple, max_length=_MAX_LIST_ITEMS
    )
    overall_status: EnumDogfoodStatus = Field(
        ..., description="Aggregate health status across all dimensions"
    )

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, value: str) -> str:
        """Validate full SemVer, including optional prerelease and build metadata."""
        if not _SEMVER_PATTERN.match(value):
            msg = (
                f"Invalid schema_version: {value}. Expected full SemVer "
                "(e.g., '1.0.0', '1.0.0-alpha.1', or '1.0.0+build.7')"
            )
            raise ValueError(msg)
        return value

    @field_validator("captured_at")
    @classmethod
    def validate_captured_at(cls, value: str) -> str:
        """Validate ISO 8601 timestamps while accepting a trailing Z timezone marker."""
        normalized = value.replace("Z", "+00:00")
        try:
            datetime.fromisoformat(normalized)
        except ValueError as exc:
            msg = f"Invalid captured_at timestamp: {value}. Expected ISO 8601"
            raise ValueError(msg) from exc
        return value
