# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""CLI runtime that plans the core dev-tag pin chain dispatches (OMN-22360).

A dev merge to omnibase_core is never "due" by the release-count bound, so the
scheduled decide step also asks this plan which opted-in consumers still lock an
older core dev tag. The plan prints, in order::

    stale=<comma separated consumers locking a tag older than the newest>
    dispatch=publish-downstream-pin-bump.yml override_tag=<newest tag>   (stale non-empty)
    dispatch=<train repo>/<train workflow>                               (stale empty)

The train line is the last hop of the chain: once every opted-in consumer locks the
newest tag, the downstream consumer that pins them together is dispatched by
``workflow_dispatch``. Exit 0 when the plan was made, 1 when a consumer's lock could
not be read.

Usage::

    python -m omnibase_core.nodes.node_dependency_pins_check_effect.runtime_dependency_pin_dispatch \\
        --manifest docs/downstream-repos.yaml --clones "$RUNNER_TEMP" --newest-tag <tag> \\
        --train-repo omnimarket --train-workflow sibling-pin-train.yml
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.version_drift.model_dependency_pin_manifest import (
    ModelDependencyPinManifest,
)
from omnibase_core.utils.util_safe_yaml_loader import load_yaml_content_as_model
from omnibase_core.validation.validator_first_party_ref import dev_tag_pattern

__all__ = ["locked_core_tag", "main", "run"]

_DISTRIBUTION = "omnibase-core"
_PUBLISH_WORKFLOW = "publish-downstream-pin-bump.yml"


def locked_core_tag(lock: Path) -> str:
    """The dev merge tag a lockfile resolves ``omnibase-core`` to."""
    document = tomllib.loads(lock.read_text("utf-8"))
    pattern = re.compile(r"[?&]tag=(" + dev_tag_pattern().strip("^$") + r")(?:[#&]|$)")
    for package in document.get("package", []):
        if package.get("name") != _DISTRIBUTION:
            continue
        match = pattern.search(str(package.get("source", {}).get("git", "")))
        if match is not None:
            return match.group(1)
    raise ModelOnexError(
        message=f"{lock} locks no {_DISTRIBUTION} dev merge tag",
        error_code=EnumCoreErrorCode.INVALID_INPUT,
    )


def run(argv: list[str] | None = None) -> int:
    """Print the dispatch plan for the opted-in consumers."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--clones", type=Path, required=True)
    parser.add_argument("--newest-tag", required=True)
    parser.add_argument("--train-repo", required=True)
    parser.add_argument("--train-workflow", required=True)
    args = parser.parse_args(argv)
    if re.fullmatch(dev_tag_pattern(), args.newest_tag) is None:
        sys.stderr.write(f"ERROR: {args.newest_tag!r} is not a dev merge tag\n")
        return 1
    try:
        manifest = load_yaml_content_as_model(
            args.manifest.read_text("utf-8"), ModelDependencyPinManifest
        )
        opted = [r for r in manifest.repos if r.dependency_pin is not None]
        stale = [
            r.name
            for r in opted
            if r.dependency_pin is not None
            and locked_core_tag(args.clones / r.name / r.dependency_pin.lock)
            < args.newest_tag
        ]
    except (OSError, ValueError, ModelOnexError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1
    sys.stdout.write(f"stale={','.join(stale)}\n")
    if stale:
        sys.stdout.write(
            f"dispatch={_PUBLISH_WORKFLOW} override_tag={args.newest_tag}\n"
        )
    elif opted:
        sys.stdout.write(f"dispatch={args.train_repo}/{args.train_workflow}\n")
    return 0


def main() -> int:
    """Console entry point."""
    return run()


if __name__ == "__main__":
    sys.exit(main())
