# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Authentication of the ``partner_mcp`` block (OMN-26810)."""

from __future__ import annotations

import re
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from omnibase_core.enums.enum_partner_mcp_auth_scheme import EnumPartnerMcpAuthScheme

_HTTP_TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")


class ModelContractPartnerMcpAuth(BaseModel):
    """Scheme, header and the NAME of the credential (never its value)."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    scheme: EnumPartnerMcpAuthScheme = Field(..., description="none, bearer or header.")
    header_name: str | None = Field(
        ..., description="Header carrying the secret; only for scheme header."
    )
    credential_ref: str | None = Field(
        ..., description="A secret NAME resolved at the effect boundary."
    )

    @model_validator(mode="after")
    def _validate_scheme_fields(self) -> Self:
        if self.scheme == EnumPartnerMcpAuthScheme.HEADER:
            name = self.header_name
            if name is None or not _HTTP_TOKEN.fullmatch(name):
                raise ValueError(
                    "auth.header_name must be a valid HTTP token for scheme header"
                )
            if name.lower() == "authorization":
                raise ValueError("auth.header_name must not be Authorization")
        elif self.header_name is not None:
            raise ValueError(
                f"auth.header_name must be null for scheme {self.scheme.value}"
            )
        if self.scheme == EnumPartnerMcpAuthScheme.NONE:
            if self.credential_ref is not None:
                raise ValueError("auth.credential_ref must be null for scheme none")
        elif not self.credential_ref:
            raise ValueError(
                f"auth.credential_ref is required for scheme {self.scheme.value}"
            )
        return self
