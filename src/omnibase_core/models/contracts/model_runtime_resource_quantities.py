# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The CPU and memory quantities of one bound of a container's runtime resources (OMN-28035).

A quantity is written the way Kubernetes writes it, so the renderer copies it into a manifest
unchanged: CPU as whole or fractional cores or as millicores (an ``m`` suffix), memory as bytes
with an optional binary (``Ki`` ... ``Ei``) or decimal (``k`` ... ``E``) suffix. The exponent
form Kubernetes also reads is refused, because a contract and a settings row are read by people
and the suffixed form is the one every manifest in the workspace uses. A YAML number is taken as
its text, so an unquoted whole number of cores validates.
"""

from __future__ import annotations

import re
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError

_CPU_QUANTITY = re.compile(r"^(?:\d+(?:\.\d+)?|\.\d+)(?P<milli>m?)$")
_MEMORY_QUANTITY = re.compile(
    r"^(?P<number>\d+(?:\.\d+)?)(?P<suffix>Ki|Mi|Gi|Ti|Pi|Ei|k|M|G|T|P|E)?$"
)
# The suffix tables are the Kubernetes quantity grammar's own, not settings.
_BINARY_BASE = 2
_DECIMAL_BASE = 10
_SUFFIX_POWER: dict[str, tuple[int, int]] = {
    "Ki": (_BINARY_BASE, 10),
    "Mi": (_BINARY_BASE, 20),
    "Gi": (_BINARY_BASE, 30),
    "Ti": (_BINARY_BASE, 40),
    "Pi": (_BINARY_BASE, 50),
    "Ei": (_BINARY_BASE, 60),
    "k": (_DECIMAL_BASE, 3),
    "M": (_DECIMAL_BASE, 6),
    "G": (_DECIMAL_BASE, 9),
    "T": (_DECIMAL_BASE, 12),
    "P": (_DECIMAL_BASE, 15),
    "E": (_DECIMAL_BASE, 18),
}
_MILLI = Decimal(1000)


def cpu_millicores(quantity: str) -> Decimal:
    """The CPU quantity in millicores; the quantity has passed the model's check."""
    if quantity.endswith("m"):
        return Decimal(quantity[:-1])
    return Decimal(quantity) * _MILLI


def memory_bytes(quantity: str) -> Decimal:
    """The memory quantity in bytes; the quantity has passed the model's check."""
    match = _MEMORY_QUANTITY.match(quantity)
    if match is None:
        raise ModelOnexError(
            message=f"{quantity!r} is not a Kubernetes memory quantity",
            error_code=EnumCoreErrorCode.INVALID_INPUT,
        )
    number = Decimal(match.group("number"))
    suffix = match.group("suffix")
    if suffix is None:
        return number
    base, power = _SUFFIX_POWER[suffix]
    return number * Decimal(base) ** power


class ModelRuntimeResourceQuantities(BaseModel):
    """The CPU and memory of one bound (requests, limits or the declared need); an absent value is not rendered."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cpu: str | None = Field(
        default=None,
        description="Kubernetes CPU quantity: cores (whole or fractional) or millicores with an m suffix.",
    )
    memory: str | None = Field(
        default=None,
        description="Kubernetes memory quantity: bytes with an optional binary or decimal suffix.",
    )

    @field_validator("cpu", "memory", mode="before")
    @classmethod
    def _number_as_text(cls, value: object) -> object:
        if isinstance(value, bool):
            return value
        if isinstance(value, int | float):
            return str(value)
        return value

    @field_validator("cpu")
    @classmethod
    def _cpu_is_a_quantity(cls, value: str | None) -> str | None:
        if value is not None and (
            _CPU_QUANTITY.match(value) is None or cpu_millicores(value) <= 0
        ):
            raise ValueError(
                f"cpu {value!r} is not a positive Kubernetes CPU quantity (cores, or millicores ending in m)"
            )
        return value

    @field_validator("memory")
    @classmethod
    def _memory_is_a_quantity(cls, value: str | None) -> str | None:
        if value is not None and (
            _MEMORY_QUANTITY.match(value) is None or memory_bytes(value) <= 0
        ):
            raise ValueError(
                f"memory {value!r} is not a positive Kubernetes memory quantity (bytes with an optional Ki, Mi, Gi, Ti, Pi, Ei, k, M, G, T, P or E suffix)"
            )
        return value

    def as_manifest(self) -> dict[str, str]:
        """The set quantities, keyed as a manifest's resources block keys them."""
        return {
            name: value
            for name, value in (("cpu", self.cpu), ("memory", self.memory))
            if value is not None
        }


__all__ = ["ModelRuntimeResourceQuantities", "cpu_millicores", "memory_bytes"]
