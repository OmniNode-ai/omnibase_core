# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Bump an opted-in consumer's omnibase-core dev tag (OMN-21478, OMN-22360).

The bump moves the pyproject git source tag, then the consumer's hook revisions of
the policy's hook repositories and the declared companion files that cite the core
dev tag, so the whole tree validates against the dependency-pin check together.

Run with ``python -m omnibase_core.nodes.node_dependency_pin_bump_effect.runtime_dependency_pin_bump``.
The workflow refreshes the consumer's lockfile after this handler succeeds.
"""

from __future__ import annotations

import re
import tomllib
from importlib import resources
from pathlib import Path

from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.errors.model_onex_error import ModelOnexError
from omnibase_core.models.configuration.model_network_defaults import (
    ModelNetworkDefaults,
)
from omnibase_core.models.dependency_direction.model_repo_layer_map import (
    ModelRepoLayerMap,
)
from omnibase_core.models.version_drift.model_dependency_pin_bump_request import (
    ModelDependencyPinBumpRequest,
)
from omnibase_core.models.version_drift.model_dependency_pin_bump_result import (
    ModelDependencyPinBumpResult,
)
from omnibase_core.models.version_drift.model_dependency_pin_manifest import (
    ModelDependencyPinManifest,
)
from omnibase_core.utils.util_safe_yaml_loader import load_yaml_content_as_model
from omnibase_core.validation.checker_dependency_pins import bounded_hook_pins
from omnibase_core.validation.validator_dependency_pins import (
    load_dependency_pin_policy,
)
from omnibase_core.validation.validator_first_party_ref import dev_tag_pattern

__all__ = ["HandlerDependencyPinBump"]

_DISTRIBUTION = "omnibase-core"


def _source_url() -> str:
    """The git URL of this package, built from the repository layer map."""
    layer_map = load_yaml_content_as_model(
        resources.files("omnibase_core")
        .joinpath("contracts/repo_layers.yaml")
        .read_text("utf-8"),
        ModelRepoLayerMap,
    )
    repo = next(e.repo for e in layer_map.repos if _DISTRIBUTION in e.distributions)
    git_host = ModelNetworkDefaults.load().source_control_host
    return f"https://{git_host}/{layer_map.github_org}/{repo}"


def _rewrite_hook_revs(
    path: Path, request: ModelDependencyPinBumpRequest, dependency_tag: str
) -> bool:
    """Move each dev-tag rev of a policy hook repository to ``dependency_tag``.

    A rev that is not a dev merge tag (a dated exemption's commit) is left alone.
    """
    if not path.is_file():
        return False
    text = path.read_bytes().decode("utf-8")
    lines = text.splitlines(keepends=True)
    changed = False
    for pin in bounded_hook_pins(text, load_dependency_pin_policy(request.policy)):
        if (
            pin.rev == dependency_tag
            or re.fullmatch(dev_tag_pattern(), pin.rev) is None
        ):
            continue
        line = lines[pin.line - 1]
        updated = line.replace(pin.rev, dependency_tag, 1)
        changed = changed or updated != line
        lines[pin.line - 1] = updated
    if changed:
        path.write_bytes("".join(lines).encode("utf-8"))
    return changed


def _rewrite_companion(path: Path, source_url: str, dependency_tag: str) -> bool:
    """Move the core dev tags that ``path`` cites.

    Both the tag that follows the core repository name and the
    ``omnibase-core-ref`` workflow input that names the validator's ref move. An
    input value that is not a whole dev merge tag is left alone.
    """
    if not path.is_file():
        return False
    repo = source_url.rsplit("/", 1)[-1]
    tag = dev_tag_pattern().strip("^$")
    reference = re.compile(r"(" + re.escape(repo) + r"[^\s\"'@]*@)(" + tag + r")")
    ref_input = re.compile(
        r"^([ \t]*" + re.escape(f"{_DISTRIBUTION}-ref") + r":[ \t]+([\"']?))"
        r"(?:" + tag + r")(?=\2(?:[ \t]|\r?$))",
        re.MULTILINE,
    )
    text = path.read_bytes().decode("utf-8")
    updated = reference.sub(lambda m: m.group(1) + dependency_tag, text)
    updated = ref_input.sub(lambda m: m.group(1) + dependency_tag, updated)
    if updated == text:
        return False
    path.write_bytes(updated.encode("utf-8"))
    return True


class HandlerDependencyPinBump:
    """Rewrite only the declared git source tag, preserving the consumer's text."""

    def handle(
        self, request: ModelDependencyPinBumpRequest
    ) -> ModelDependencyPinBumpResult:
        """Return the changed pyproject path, or None for an unchanged pin."""
        manifest, repo = request.manifest, request.repo
        repo_root, dependency_tag = request.repo_root, request.dependency_tag
        settings = load_yaml_content_as_model(
            manifest.read_text("utf-8"), ModelDependencyPinManifest
        )
        entry = next((entry for entry in settings.repos if entry.name == repo), None)
        if entry is None:
            raise ModelOnexError(
                message=(f"repository {repo!r} is absent from {manifest}"),
                error_code=EnumCoreErrorCode.INVALID_INPUT,
            )
        if entry.dependency_pin is None:
            raise ModelOnexError(
                message=(f"repository {repo!r} has no declared dependency_pin"),
                error_code=EnumCoreErrorCode.INVALID_INPUT,
            )
        if re.fullmatch(dev_tag_pattern(), dependency_tag) is None:
            raise ModelOnexError(
                message=(f"dependency tag {dependency_tag!r} is not a dev merge tag"),
                error_code=EnumCoreErrorCode.INVALID_INPUT,
            )

        source_url = _source_url()
        path = repo_root / entry.dependency_pin.pyproject
        content = path.read_bytes().decode("utf-8")
        document = tomllib.loads(content)
        try:
            source = document["tool"]["uv"]["sources"][_DISTRIBUTION]
        except (KeyError, TypeError) as exc:
            raise ModelOnexError(
                message=(f"{path}: missing omnibase-core git source"),
                error_code=EnumCoreErrorCode.INVALID_INPUT,
            ) from exc
        if (
            not isinstance(source, dict)
            or not isinstance(source.get("git"), str)
            or source["git"].rstrip("/").removesuffix(".git").casefold()
            != source_url.casefold()
            or not isinstance(source.get("tag"), str)
            or "rev" in source
            or "branch" in source
        ):
            raise ModelOnexError(
                message=(
                    f"{path}: omnibase-core must be a tagged git source of "
                    f"{source_url} without rev or branch"
                ),
                error_code=EnumCoreErrorCode.INVALID_INPUT,
            )
        old_tag = source["tag"]
        changed: list[Path] = []
        if old_tag != dependency_tag:
            source["tag"] = dependency_tag
            for match in re.finditer(
                r"([\"'])(" + re.escape(old_tag) + r")\1", content
            ):
                updated = (
                    content[: match.start(2)] + dependency_tag + content[match.end(2) :]
                )
                try:
                    matches_document = tomllib.loads(updated) == document
                except tomllib.TOMLDecodeError:
                    continue
                if matches_document:
                    path.write_bytes(updated.encode("utf-8"))
                    changed.append(path)
                    break
            else:
                raise ModelOnexError(
                    message=(
                        f"{path}: cannot rewrite omnibase-core tag preserving TOML"
                    ),
                    error_code=EnumCoreErrorCode.INVALID_INPUT,
                )
        hooks = repo_root / entry.dependency_pin.pre_commit
        if _rewrite_hook_revs(hooks, request, dependency_tag):
            changed.append(hooks)
        for companion in entry.dependency_pin.companions:
            target = repo_root / companion
            if _rewrite_companion(target, source_url, dependency_tag):
                changed.append(target)
        return ModelDependencyPinBumpResult(
            changed_path=path if path in changed else None,
            changed_paths=tuple(changed),
        )
