# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
from pydantic import BaseModel, Field


class Name(BaseModel):
    value: str = Field(min_length=1, max_length=64)
