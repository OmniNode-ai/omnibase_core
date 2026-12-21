# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""
Model for generic connection configuration.

This model serves as a fallback for unknown service types,
providing a flexible but still typed structure.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.models.configuration.model_contract_parameter_defaults import (
    contract_parameter_int,
)


class ModelGenericConnectionConfig(BaseModel):
    """Generic connection configuration for unknown service types."""

    model_config = ConfigDict(extra="forbid")

    host: str | None = Field(default=None, description="Service host")
    port: int | None = Field(default=None, description="Service port")
    url: str | None = Field(default=None, description="Connection URL")
    auth_type: str | None = Field(default=None, description="Authentication type")
    credentials: dict[str, str] | None = Field(
        default=None,
        description="Authentication credentials",
    )
    options: dict[str, str] | None = Field(
        default=None,
        description="Additional connection options",
    )
    timeout_seconds: int | None = Field(
        default=contract_parameter_int("timeout_seconds"),
        description="Connection timeout in seconds",
    )
