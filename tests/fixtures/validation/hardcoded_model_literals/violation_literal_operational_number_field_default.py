# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
from pydantic import BaseModel, Field


class Policy(BaseModel):
    max_retries: int = Field(default=3, ge=0, le=10)
