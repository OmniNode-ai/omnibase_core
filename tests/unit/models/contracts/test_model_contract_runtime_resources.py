# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The node contract's runtime_resources block (OMN-28035 AC1) and its declared need (OMN-27559)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from omnibase_core.enums import EnumNodeType
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.contracts import (
    ModelAlgorithmConfig,
    ModelAlgorithmFactorConfig,
    ModelContractCompute,
    ModelPerformanceRequirements,
)
from omnibase_core.models.contracts.model_container_runtime_resources import (
    ModelContainerRuntimeResources,
)
from omnibase_core.models.contracts.model_contract_runtime_resources import (
    ModelContractRuntimeResources,
)
from omnibase_core.models.contracts.model_runtime_resource_quantities import (
    ModelRuntimeResourceQuantities,
    cpu_millicores,
    memory_bytes,
)
from omnibase_core.models.primitives.model_semver import ModelSemVer

pytestmark = pytest.mark.unit

_BLOCK = {
    "containers": {
        "fill-tick": {
            "requests": {"cpu": "100m", "memory": "1Gi"},
            "limits": {"cpu": 1, "memory": "4Gi"},
            "need": {"memory": "512Mi"},
        }
    }
}


def _contract_kwargs() -> dict[str, object]:
    return {
        "name": "node_test_runtime_resources",
        "contract_version": ModelSemVer(major=1, minor=0, patch=0),
        "description": "Test contract for the runtime_resources block.",
        "node_type": EnumNodeType.COMPUTE_GENERIC,
        "input_model": "omnibase_core.models.test.ModelInput",
        "output_model": "omnibase_core.models.test.ModelOutput",
        "algorithm": ModelAlgorithmConfig(
            algorithm_type="test_algorithm",
            factors={
                "factor1": ModelAlgorithmFactorConfig(
                    weight=1.0, calculation_method="default"
                )
            },
        ),
        "performance": ModelPerformanceRequirements(single_operation_max_ms=1000),
    }


def test_runtime_resources_block_validates_on_a_contract() -> None:
    contract = ModelContractCompute(**_contract_kwargs(), runtime_resources=_BLOCK)
    assert contract.runtime_resources is not None
    fill = contract.runtime_resources.containers["fill-tick"]
    assert fill.limits.memory == "4Gi"
    # An unquoted YAML number of cores is taken as its text.
    assert fill.limits.cpu == "1"
    assert fill.as_manifest() == {
        "requests": {"cpu": "100m", "memory": "1Gi"},
        "limits": {"cpu": "1", "memory": "4Gi"},
    }


def test_runtime_resources_absent_is_none() -> None:
    assert ModelContractCompute(**_contract_kwargs()).runtime_resources is None


@pytest.mark.parametrize(
    ("bound", "resource", "value"),
    [
        ("limits", "memory", "4GB"),
        ("limits", "memory", "four"),
        ("limits", "memory", "-1Gi"),
        ("limits", "memory", "0"),
        ("limits", "cpu", "1000mm"),
        ("requests", "cpu", "1e3"),
        ("requests", "cpu", "0m"),
    ],
)
def test_runtime_resources_malformed_quantity_refused(
    bound: str, resource: str, value: str
) -> None:
    block = {"containers": {"app": {bound: {resource: value}}}}
    with pytest.raises(ValidationError):
        ModelContractCompute(**_contract_kwargs(), runtime_resources=block)


def test_runtime_resources_request_above_limit_refused() -> None:
    with pytest.raises(ValidationError, match="above its limit"):
        ModelContainerRuntimeResources(
            requests={"memory": "2Gi"}, limits={"memory": "1Gi"}
        )


def test_runtime_resources_unknown_key_refused() -> None:
    with pytest.raises(ValidationError):
        ModelContractRuntimeResources.model_validate(
            {"containers": {"app": {"limit": {"memory": "1Gi"}}}}
        )
    with pytest.raises(ValidationError):
        ModelRuntimeResourceQuantities.model_validate({"ephemeral": "1Gi"})


def test_runtime_resources_bad_container_name_refused() -> None:
    with pytest.raises(ValidationError, match="container names"):
        ModelContractRuntimeResources.model_validate(
            {"containers": {"Fill_Tick": {"limits": {"memory": "1Gi"}}}}
        )


def test_runtime_resources_empty_containers_refused() -> None:
    with pytest.raises(ValidationError):
        ModelContractRuntimeResources.model_validate({"containers": {}})


def test_runtime_resources_quantity_units() -> None:
    assert memory_bytes("4Gi") == 4 * 2**30
    assert memory_bytes("1G") == 10**9
    assert memory_bytes("512Mi") == 512 * 2**20
    assert cpu_millicores("1") == 1000
    assert cpu_millicores("0.5") == 500
    assert cpu_millicores("250m") == 250


# OMN-27559: a limit of 8 GB on a service declared to need more is refused; at or above the need passes.


def test_memory_limit_8gb_refused() -> None:
    with pytest.raises(ValidationError, match="below the declared need"):
        ModelContainerRuntimeResources(
            limits={"memory": "8Gi"}, need={"memory": "12Gi"}
        )


def test_memory_limit_8gb_refused_from_an_override() -> None:
    declared = ModelContainerRuntimeResources(
        limits={"memory": "16Gi"}, need={"memory": "12Gi"}
    )
    with pytest.raises(ValidationError, match="below the declared need"):
        declared.with_overrides({"limits": {"memory": "8Gi"}})


def test_memory_limit_sufficient_passes() -> None:
    declared = ModelContainerRuntimeResources(
        limits={"memory": "16Gi"}, need={"memory": "12Gi"}
    )
    assert (
        declared.with_overrides({"limits": {"memory": "12Gi"}}).limits.memory == "12Gi"
    )
    assert ModelContainerRuntimeResources(
        limits={"memory": "8Gi"}, need={"memory": "8Gi"}
    ).as_manifest() == {"limits": {"memory": "8Gi"}}


def test_runtime_resources_override_outside_the_grammar_refused() -> None:
    declared = ModelContainerRuntimeResources(limits={"memory": "1Gi"})
    with pytest.raises(ModelOnexError, match="override bounds"):
        declared.with_overrides({"limit": {"memory": "2Gi"}})
    with pytest.raises(ModelOnexError, match="resources"):
        declared.with_overrides({"limits": {"gpu": "1"}})
