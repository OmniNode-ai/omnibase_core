# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The document ``contracts/parameter_defaults.yaml`` and its reader (OMN-28041).

A limit, timeout, retry count, size or threshold lives only as a contract default in that
document; the settings store overrides it through the ``${env.NAME:default}`` reference the
contract writes (see ``omnibase_core.overlays.contract_env_ref``). Code calls
:func:`contract_parameter_int` and never holds a default of its own. An unknown name or a value
that is not a whole number fails closed with a typed error, so a broken contract stops the import
instead of passing a made-up number.
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.configuration.model_contract_parameter_default import (
    ModelContractParameterDefault,
)

__all__ = ["ModelContractParameterDefaults", "contract_parameter_int"]

_RESOURCE: Final[str] = "parameter_defaults.yaml"


class ModelContractParameterDefaults(BaseModel):
    """Every numeric parameter that lives only as a contract default, by name."""

    model_config = ConfigDict(frozen=True, extra="forbid", from_attributes=True)

    schema_version: int = Field(ge=1, description="Document schema version")
    parameters: dict[str, ModelContractParameterDefault] = Field(
        min_length=1, description="Contract defaults, by parameter name"
    )


@lru_cache(maxsize=1)
def _packaged() -> ModelContractParameterDefaults:
    """The packaged contract of numeric parameter defaults."""
    from omnibase_core.utils.util_safe_yaml_loader import load_yaml_content_as_model

    raw = (
        resources.files("omnibase_core.contracts")
        .joinpath(_RESOURCE)
        .read_text(encoding="utf-8")
    )
    return load_yaml_content_as_model(raw, ModelContractParameterDefaults)


def contract_parameter_int(name: str) -> int:
    """The whole-number contract default of ``name``, with the settings store's override applied."""
    from omnibase_core.overlays.contract_env_ref import expand_contract_env_refs

    declared = _packaged().parameters.get(name)
    if declared is None:
        raise ModelOnexError(
            f"{_RESOURCE} declares no parameter {name!r}.",
            EnumCoreErrorCode.INVALID_CONFIGURATION,
        )
    text = expand_contract_env_refs(declared.value).strip()
    try:
        return int(text)
    except ValueError as exc:
        raise ModelOnexError(
            f"{_RESOURCE}: parameter {name!r} resolved to {text!r}, not a whole number.",
            EnumCoreErrorCode.INVALID_CONFIGURATION,
        ) from exc
