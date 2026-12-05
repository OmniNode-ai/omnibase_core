# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Contract-declared partner MCP adapter block (OMN-26810).

Schema for the top-level ``partner_mcp:`` section of a node ``contract.yaml``.
This model checks the shape of the block itself (core rules 1, 5, 5a, 6 and a
duplicate ``exposed_name``); the rules that read the ``mcp:`` block as well
(2, 3, 4, 7) run in ``ModelContractBase``. Anything that needs a node's own
model classes is a gate in the consuming repository, never here.
"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from omnibase_core.enums.enum_partner_mcp_auth_scheme import EnumPartnerMcpAuthScheme
from omnibase_core.enums.enum_partner_mcp_egress_destination import (
    EnumPartnerMcpEgressDestination,
)
from omnibase_core.models.contracts.model_contract_partner_mcp_auth import (
    ModelContractPartnerMcpAuth,
)
from omnibase_core.models.contracts.model_contract_partner_mcp_circuit import (
    ModelContractPartnerMcpCircuit,
)
from omnibase_core.models.contracts.model_contract_partner_mcp_egress import (
    ModelContractPartnerMcpEgress,
)
from omnibase_core.models.contracts.model_contract_partner_mcp_identity import (
    ModelContractPartnerMcpIdentity,
)
from omnibase_core.models.contracts.model_contract_partner_mcp_tool import (
    ModelContractPartnerMcpTool,
)
from omnibase_core.models.contracts.model_contract_partner_mcp_upstream import (
    ModelContractPartnerMcpUpstream,
)


class ModelContractPartnerMcp(BaseModel):
    """A partner MCP adapter: partner, upstream, auth, egress, circuit, tools."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    adapter_contract_version: Literal[1] = Field(
        ..., description="Version of this block's shape; only 1 exists."
    )
    partner: ModelContractPartnerMcpIdentity = Field(..., description="The partner.")
    upstream: ModelContractPartnerMcpUpstream = Field(
        ..., description="Overlay id and timeout budget inputs."
    )
    auth: ModelContractPartnerMcpAuth = Field(..., description="Authentication.")
    egress: ModelContractPartnerMcpEgress = Field(..., description="Egress limits.")
    circuit: ModelContractPartnerMcpCircuit = Field(..., description="Circuit breaker.")
    tools: list[ModelContractPartnerMcpTool] = Field(
        ..., min_length=1, description="One row per mcp.tools entry, and the reverse."
    )

    @model_validator(mode="after")
    def _validate_block(self) -> Self:
        prefix = f"{self.partner.id}_"
        for tool in self.tools:
            if not tool.exposed_name.startswith(prefix) or len(
                tool.exposed_name
            ) == len(prefix):
                raise ValueError(
                    f"tools.exposed_name '{tool.exposed_name}' must start with "
                    f"partner.id prefix '{prefix}'"
                )
        names = [tool.exposed_name for tool in self.tools]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"duplicate tools.exposed_name: {duplicates}")
        if self.egress.destination == EnumPartnerMcpEgressDestination.EXTERNAL:
            raise ValueError(
                "egress.destination: egress_destination_unsupported "
                "(external is refused in adapter_contract_version 1)"
            )
        if (
            self.auth.scheme == EnumPartnerMcpAuthScheme.NONE
            and self.egress.destination != EnumPartnerMcpEgressDestination.LAB
        ):
            raise ValueError("auth.scheme none requires egress.destination lab")
        return self
