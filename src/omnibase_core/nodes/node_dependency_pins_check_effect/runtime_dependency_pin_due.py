# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""CLI runtime that says whether a consumer is due a pin bump (OMN-22360).

A consumer is due when the dependency-pin check, run with both release bounds
tightened by the policy's ``due_margin_releases``, reports a release or hook revision
past that tightened bound -- one release before the real bound would turn the
consumer red. The scheduled dispatch (``schedule-downstream-pin-bump.yml``) runs this
per opted-in consumer and dispatches ``publish-downstream-pin-bump.yml`` when any is due.

Usage::

    python -m omnibase_core.nodes.node_dependency_pins_check_effect.runtime_dependency_pin_due \\
        ../omnibase_infra --repo omnibase_infra --hook-history .

Prints ``due=true`` or ``due=false`` and one line per reason. Exit 0 when the question
was answered, 1 when the check could not run.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.container.model_onex_container import ModelONEXContainer
from omnibase_core.nodes.node_dependency_pins_check_effect.handler import (
    NodeDependencyPinsCheckEffect,
)
from omnibase_core.nodes.node_dependency_pins_check_effect.runtime_dependency_pins_check import (
    build_container,
)
from omnibase_core.validation.checker_dependency_pins import (
    RULE_HOOK_BEHIND,
    RULE_RELEASE,
)
from omnibase_core.validation.validator_dependency_pins import (
    ValidatorDependencyPins,
    load_dependency_pin_policy,
    load_layer_order,
)

__all__ = ["main", "run"]

_FACTS_TOKEN = NodeDependencyPinsCheckEffect


def run(
    argv: list[str] | None = None, *, container: ModelONEXContainer | None = None
) -> int:
    """Print whether the target repository is due a pin bump."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--repo")
    parser.add_argument("--layer-order", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--hook-history")
    parser.add_argument("--today", type=date.fromisoformat)
    args = parser.parse_args(argv)
    owned = container is None
    if container is None:
        container = build_container()
    try:
        policy = load_dependency_pin_policy(args.policy)
        margin = policy.due_margin_releases
        tightened = policy.model_copy(
            update={
                "max_releases_behind": max(0, policy.max_releases_behind - margin - 1),
                "hook_rev_max_releases_behind": max(
                    0, policy.hook_rev_max_releases_behind - margin - 1
                ),
            }
        )
        validator = ValidatorDependencyPins(
            container.get_service(_FACTS_TOKEN).handle,
            contract=None,
            layer_order=load_layer_order(args.layer_order),
            policy=tightened,
            repo=args.repo,
            hook_history_dir=args.hook_history,
            today=args.today,
        )
        if not validator.manifests([args.target]):
            raise ModelOnexError(
                message=f"no dependency manifest under {args.target}",
                error_code=EnumCoreErrorCode.FILE_NOT_FOUND,
            )
        issues = validator.validate([args.target]).issues
    except (OSError, ValueError, ModelOnexError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1
    finally:
        if owned:
            container.close()
    reasons = [i for i in issues if i.code in (RULE_RELEASE, RULE_HOOK_BEHIND)]
    sys.stdout.write(f"due={'true' if reasons else 'false'}\n")
    for issue in reasons:
        sys.stdout.write(f"{issue.code}: {issue.message}\n")
    return 0


def main() -> int:
    """Console entry point."""
    return run()


if __name__ == "__main__":
    sys.exit(main())
