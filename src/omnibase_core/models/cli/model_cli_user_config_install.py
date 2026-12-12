# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Install metadata in ``~/.onex/config.yaml``."""

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.enums.enum_install_mode import EnumInstallMode


class ModelCliUserConfigInstall(BaseModel):
    """Persisted installation classification used by ``onex doctor``."""

    model_config = ConfigDict(
        extra="forbid",
        from_attributes=True,
        frozen=True,
    )

    mode: EnumInstallMode = Field(
        default=EnumInstallMode.CUSTOMER,
        description="customer by default; developer runs repository and tool checks",
    )


__all__ = ["ModelCliUserConfigInstall"]
