# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""CLI adapter of the module-entry check (OMN-28348).

Usage::

    python -m omnibase_core.nodes.node_module_entry_check_compute.runtime_module_entry_check [--root DIR]
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from functools import cache
from importlib import resources
from pathlib import Path

from omnibase_core.enums.enum_injection_scope import EnumInjectionScope
from omnibase_core.enums.enum_module_entry_state import EnumModuleEntryState
from omnibase_core.enums.enum_service_lifecycle import EnumServiceLifecycle
from omnibase_core.models.container.model_onex_container import ModelONEXContainer
from omnibase_core.models.container.model_registry_config import (
    create_default_registry_config,
)
from omnibase_core.models.nodes.module_entry_check.model_module_entry_check_input import (
    ModelModuleEntryCheckInput,
)
from omnibase_core.models.nodes.module_entry_check.model_module_entry_check_report import (
    ModelModuleEntryCheckReport,
)
from omnibase_core.models.nodes.no_utcnow_check.model_source_file import ModelSourceFile
from omnibase_core.models.nodes.source_file_gather.model_source_file_gather_input import (
    ModelSourceFileGatherInput,
)
from omnibase_core.nodes.node_module_entry_check_compute.handler import (
    NodeModuleEntryCheckCompute,
)
from omnibase_core.nodes.node_module_entry_check_compute.matcher_module_entry import (
    command_targets,
    has_entry_block,
)
from omnibase_core.nodes.node_source_file_gather_effect.handler import (
    NodeSourceFileGatherEffect,
)
from omnibase_core.utils.util_run_coro_sync import run_coro_sync
from omnibase_core.utils.util_safe_yaml_loader import load_yaml_mapping_no_duplicates

__all__ = ["main"]

_COMMAND_FILES = (
    ".github/workflows/*.yml",
    ".github/workflows/*.yaml",
    ".github/actions/**/action.yml",
    ".github/actions/**/action.yaml",
    ".pre-commit-config.yaml",
    ".pre-commit-hooks.yaml",
)
_BASELINE = ".onex_ratchets/module_entry_baseline.txt"


@cache
def _container() -> ModelONEXContainer:
    """Bind this runtime's effect and COMPUTE node in a container, built once."""
    container = ModelONEXContainer(enable_service_registry=False)
    registry = container.initialize_service_registry(
        create_default_registry_config().model_copy(
            update={"lazy_loading_enabled": False}
        )
    )
    for implementation in (NodeModuleEntryCheckCompute, NodeSourceFileGatherEffect):
        run_coro_sync(
            registry.register_service(
                implementation,
                implementation,
                EnumServiceLifecycle.SINGLETON,
                EnumInjectionScope.GLOBAL,
            )
        )
    return container


def _scanned_packages() -> list[str]:
    """The rule rows of this node's contract; none when it cannot be read, and then the run fails."""
    package = resources.files("omnibase_core.nodes.node_module_entry_check_compute")
    contract = Path(str(package.joinpath("contract.yaml")))
    files, _ = _gather([contract], contract.parent)
    if not files:
        return []
    rows = load_yaml_mapping_no_duplicates(files[0].source, source=files[0].path)[
        "scanned_packages"
    ]
    return [str(row) for row in rows] if isinstance(rows, list) else []


def _gather(paths: list[Path], root: Path) -> tuple[list[ModelSourceFile], list[str]]:
    """Read the named files through the EFFECT node."""
    if not paths:
        return [], []
    output = (
        _container()
        .get_service(NodeSourceFileGatherEffect)
        .handle(
            ModelSourceFileGatherInput(
                root=str(root),
                explicit_paths=[str(path) for path in paths],
                include_patterns=["*"],
            )
        )
    )
    files = []
    for file in output.files:
        path = Path(file.path)
        label = (
            path.relative_to(root).as_posix()
            if path.is_relative_to(root)
            else str(path)
        )
        files.append(ModelSourceFile(path=label, source=file.source))
    return files, [f"{item.path}: {item.reason}" for item in output.skipped]


def _state(module: str) -> EnumModuleEntryState:
    """Find a module and read its source; the target is never imported or run."""
    try:
        spec = importlib.util.find_spec(module)
    except (
        AttributeError,
        ImportError,
        OSError,
        RuntimeError,
        SyntaxError,
        SystemExit,
        TypeError,
        ValueError,
    ):
        # A parent package that cannot be imported: the command fails by itself.
        return EnumModuleEntryState.NOT_JUDGED
    if spec is None:
        return EnumModuleEntryState.NOT_JUDGED
    if spec.submodule_search_locations is not None:
        runnable = any(
            (Path(location) / "__main__.py").is_file()
            for location in spec.submodule_search_locations
        )
        return (
            EnumModuleEntryState.HAS_ENTRY
            if runnable
            else EnumModuleEntryState.NO_ENTRY
        )
    if spec.origin is None or not spec.origin.endswith(".py"):
        return EnumModuleEntryState.NOT_JUDGED
    origin = Path(spec.origin)
    sources, _ = _gather([origin], origin.parent)
    if not sources:
        return EnumModuleEntryState.NOT_JUDGED
    return (
        EnumModuleEntryState.HAS_ENTRY
        if has_entry_block(sources[0].source)
        else EnumModuleEntryState.NO_ENTRY
    )


def _display(report: ModelModuleEntryCheckReport) -> None:
    """Print each finding with file, line and module, then the counts."""
    for target in report.not_judged:
        sys.stdout.write(
            f"not judged: {target.path}:{target.line}: {target.module} (not found "
            "or not readable in the installed packages)\n"
        )
    for target in report.refused:
        sys.stdout.write(
            f"{target.path}:{target.line}: {target.module} has no entry point; "
            "python -m runs nothing and exits 0\n"
        )
    for row in report.stale:
        sys.stdout.write(f"stale baseline line: {row} (refuses nothing; remove it)\n")
    for problem in report.problems:
        sys.stdout.write(f"{problem}\n")
    sys.stdout.write(
        f"module-entry check: judged={report.judged} "
        f"not_judged={len(report.not_judged)} refused={len(report.refused)} "
        f"listed={len(report.listed)}\n"
    )


def main(argv: list[str] | None = None) -> int:
    """Check the repository under ``--root``; exit 1 on any finding."""
    parser = argparse.ArgumentParser(prog="check-module-entry")
    parser.add_argument("--root", default=".", help="Repository to check.")
    root = Path(parser.parse_args(argv).root).resolve()
    paths = sorted(
        path
        for pattern in _COMMAND_FILES
        for path in root.glob(pattern)
        if path.is_file()
    )
    baseline_path = root / _BASELINE
    files, errors = _gather(paths, root)
    baseline, baseline_errors = _gather(
        [baseline_path] if baseline_path.exists() else [], root
    )
    errors.extend(baseline_errors)
    packages = _scanned_packages()
    modules = {
        target.module for file in files for target in command_targets(file, packages)[0]
    }
    report = (
        _container()
        .get_service(NodeModuleEntryCheckCompute)
        .handle(
            ModelModuleEntryCheckInput(
                files=files,
                scanned_packages=packages,
                module_states={module: _state(module) for module in sorted(modules)},
                baseline_source=baseline[0].source if baseline else "",
            )
        )
    )
    _display(report)
    for error in errors:
        sys.stderr.write(f"ERROR: failed to read {error}\n")
    return 0 if report.passed and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
