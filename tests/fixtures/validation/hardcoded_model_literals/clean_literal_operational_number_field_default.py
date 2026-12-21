# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
from pydantic import BaseModel, Field


class Policy(BaseModel):
    max_retries: int = Field(description="read from the contract", ge=0)
    min_value: int = Field(default=0)
    cache_ttl_seconds: int | None = Field(default=None)
