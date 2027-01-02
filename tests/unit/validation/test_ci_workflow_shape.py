# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
import yaml
from pytest_split.algorithms import LeastDurationAlgorithm

pytestmark = pytest.mark.unit

WORKFLOW_PATH = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "ci.yml"

STDLIB_ONLY_GUARD_COMMANDS = {
    "exports-validation": "python3 scripts/validation/validate-all-exports.py",
    "node-purity-check": "python3 scripts/check_node_purity.py --verbose",
    "naming-conventions": "python3 scripts/validate_class_naming.py",
    "pydantic-patterns": (
        "python3 scripts/validation/validate-pydantic-patterns.py $files"
    ),
}

DEPENDENCY_GUARD_PROFILES = {
    # job id: (sync command, measured timeout budget in minutes)
    #
    # OMN-15980: mypy-validation-scripts, enum-governance,
    # contract-config-compliance, sdk-boundary-check, aislop-patterns,
    # doc-content-scan, spdx-headers, typed-bootstrap-environment-boundary,
    # duplicate-registry-ids, and pull-request-workflow-ratchet raised
    # 6/7 -> 20. These are the jobs directly evidenced hitting their OLD
    # budget on the self-hosted omnibase-ci fleet under push-event load in
    # two live runs 9 days apart (run 30860114454 / commit f87a02ac,
    # 2026-08-03; run 31596723212 / commit c81db71e, 2026-08-12) — see the
    # matching timeout-minutes comment on mypy-validation-scripts in
    # .github/workflows/ci.yml for the full byte-cited rationale.
    # breaking-schema-change, demo-path-topic-coherence,
    # dispatch-surface-test-required, and no-noncanonical-lifecycle-classes
    # were NOT observed cancelled in either run and are left at 7 —
    # evidence-scoped, not a blanket bump of every job in this dict.
    "mypy-validation-scripts": ("uv sync --frozen", 20),
    "enum-governance": ("uv sync --frozen --no-dev", 20),
    "contract-config-compliance": ("uv sync --frozen --no-dev", 20),
    "breaking-schema-change": ("uv sync --frozen --no-dev", 7),
    "sdk-boundary-check": ("uv sync --frozen", 20),
    "demo-path-topic-coherence": ("uv sync --frozen --no-dev", 7),
    "dispatch-surface-test-required": ("uv sync --frozen --no-dev", 7),
    "aislop-patterns": ("uv sync --frozen --no-dev", 20),
    "doc-content-scan": ("uv sync --frozen --no-dev", 20),
    "spdx-headers": ("uv sync --frozen --no-dev", 20),
    "typed-bootstrap-environment-boundary": ("uv sync --frozen --no-dev", 20),
    "duplicate-registry-ids": ("uv sync --frozen", 20),
    # OMN-20565: the no-env-fallbacks gate is the COMPUTE node, not a stdlib script.
    "no-env-fallbacks": ("uv sync --frozen", 20),
    "no-noncanonical-lifecycle-classes": ("uv sync --frozen --no-dev", 7),
    "pull-request-workflow-ratchet": ("uv sync --frozen --no-dev", 20),
}

# OMN-20200: workflow-level UV_HTTP_TIMEOUT is raised to 600s to match the
# existing locked-dependency install precedent after hosted CI repeatedly
# timed out reading different locked wheels at the 30s default.
NO_DEV_WORKFLOW_EXECUTION_CONTRACT = "cc8d80029ade3512b57b1d5f28a86923defe1570e55af79ea46073152de688ac"  # pragma: allowlist secret

# SHA-256 over canonical JSON of each complete audited guard job. No job key is
# excluded: steps, env, defaults, container, runs-on, if, continue-on-error,
# strategy, needs, permissions, timeout, and future job-level keys are all part
# of the contract. Updating a digest requires auditing the readable workflow
# diff first; this deliberately avoids another partial execution-surface list.
AUDITED_GUARD_JOB_EXECUTION_CONTRACTS = {
    # OMN-28303: rotated for the draft term on each job's `if:` and the draft name of
    # a required job, the only differences from the previously audited definitions.
    # OMN-21495: the job itself is unchanged; its checkout sha is now an audited
    # rotation of actions/checkout@v7, so the digest is taken after that rotation.
    "exports-validation": (
        "166b3344d901f3d525867918abf3c8231d8fbafd75bf42dd73531b184f29dfaf"  # pragma: allowlist secret
    ),
    "mypy-validation-scripts": (
        "1300edc880d91d97dd314db784dca20ec0cb66a04f1ed8e5c27a5c460d0f78b1"  # pragma: allowlist secret
    ),
    "core-infra-boundary": (
        "96c5e0ccd489b2b1932d85b3d79f1adda674194bb45a91bd1d64df349cf62af1"  # pragma: allowlist secret
    ),
    "check-deterministic-skills": (
        "c42320421938ffeb0b0e783102f206f73257d36dee68ed0e93f2e7cf4aa21e4f"  # pragma: allowlist secret
    ),
    "node-purity-check": (
        "c3b54822ad85f153530b984f1c9bffe4ce3dd4a02b31b130df10b1da9746c908"  # pragma: allowlist secret
    ),
    "enum-governance": (
        "e5ac49b24175e2a8e171af3c65cdabc94a405087371fad61163048996810b2e8"  # pragma: allowlist secret
    ),
    "contract-config-compliance": (
        "ce65f139536591f8b110762eabb6568cbc529c3e089a9f21dd6552493694af37"  # pragma: allowlist secret
    ),
    "breaking-schema-change": (
        "016a9f36ce4574d8ea03a265995deffcd5039914ea78998be2e11e3e5cf6c0f4"  # pragma: allowlist secret
    ),
    "no-env-fallbacks": (
        "9176d9a38ac6952ba0d0f4d9f82c780ff557e6af2add94f7711d579b3b14206f"  # pragma: allowlist secret
    ),
    # OMN-19252: + --exclude-files for config/hardcoded_model_config_baseline.yaml
    # (sha1 line keys are 40-hex digests; Hex High Entropy fires on every one).
    # OMN-19614: pull_request scans only the PR diff via ci_scan_scope.py
    # (checkout fetch-depth 2, a scope step, xargs reads the scoped list).
    # OMN-19612: the hook runs under `xargs -n 100 -P "$(nproc)"`, so a full-tree
    # scan no longer holds the quality gate (and the 40 test shards) for minutes.
    "detect-secrets": (
        "416df36875acdfb802123da309af2b4cdf54f611626bb9fe9d46c1df24ad1a6b"  # pragma: allowlist secret
    ),
    "sdk-boundary-check": (
        "5e5f3d4d9009ef350d09a190d49a84ed4221afc3a9acd6f01452583c8f6e6b74"  # pragma: allowlist secret
    ),
    "demo-path-topic-coherence": (
        "1dc06079077c7408b0c55d771f7b741993aa7b74257c5124a4fd4df77611e3ba"  # pragma: allowlist secret
    ),
    "dispatch-surface-test-required": (
        "82934a45b58d01f7815e1b04a38d384e54f7a3ec0d950f295f4797d00af64d2c"  # pragma: allowlist secret
    ),
    "naming-conventions": (
        "253efcec0b5b036dcac2ce5f5ee25e9d12f4219e29e69df54b631662ba416c07"  # pragma: allowlist secret
    ),
    "pydantic-patterns": (
        "caad18f6722e9a3725868739425cbd9705edd3fd21d9ffabac6adc17dcf49a9e"  # pragma: allowlist secret
    ),
    # OMN-19614: pull_request scans only the PR diff via ci_scan_scope.py.
    "aislop-patterns": (
        "6d934728fcb7f2eea94ff55d6e51847fc821e4030a9044f19ef248bd10583cd8"  # pragma: allowlist secret
    ),
    "doc-content-scan": (
        "f784799a5fa22c6624f797f094e6206ea678e8a5b538bc6a8efd0ff9d86c960f"  # pragma: allowlist secret
    ),
    "spdx-headers": (
        "3d5d976af6df1b50ba028fc8516668457a1f3af2acd4eb1392bbc6c06b0e87db"  # pragma: allowlist secret
    ),
    "typed-bootstrap-environment-boundary": (
        "3e8b5c47b8b32ae2a9ec06c30bd99edbdb3634d2eda4d452fa26ad5686ff4da7"  # pragma: allowlist secret
    ),
    "duplicate-registry-ids": (
        "2281d824eca60335f6e7ef15b2b58e1164d0d4da4f0a20a4fb6b483fea494e24"  # pragma: allowlist secret
    ),
    "no-noncanonical-lifecycle-classes": (
        "97c532351c96dd8ede258c9e5617f60d527158153ba073f825ad68d569169dd2"  # pragma: allowlist secret
    ),
    "pull-request-workflow-ratchet": (
        "dfff8e820605f234cc896904fdf6726543f96e9007219ee1b27b073f57829a47"  # pragma: allowlist secret
    ),
}

OTHER_AUDITED_GUARD_JOBS = {
    "core-infra-boundary",
    "check-deterministic-skills",
    "detect-secrets",
}

NO_DEV_DIRECT_EXECUTABLES = {
    "enum-governance": ".venv/bin/python",
    "contract-config-compliance": ".venv/bin/python",
    "breaking-schema-change": ".venv/bin/python",
    "demo-path-topic-coherence": ".venv/bin/python",
    "dispatch-surface-test-required": ".venv/bin/python",
    "aislop-patterns": ".venv/bin/python",
    "doc-content-scan": ".venv/bin/python",
    "spdx-headers": ".venv/bin/python",
    "typed-bootstrap-environment-boundary": ".venv/bin/python",
    "no-noncanonical-lifecycle-classes": ".venv/bin/python",
    "pull-request-workflow-ratchet": ".venv/bin/python",
}

FORBIDDEN_EXECUTION_ENV_KEYS = {"BASH_ENV", "ENV", "PATH"}
WORKFLOW_CONTRACT_SCOPE = "<workflow>"

EXPECTED_FIVE_MINUTE_JOBS = {
    "exports-validation",
    "core-infra-boundary",
    "check-deterministic-skills",
    "node-purity-check",
    "naming-conventions",
    "pydantic-patterns",
}


def _ci_workflow() -> dict[str, object]:
    data = yaml.safe_load(WORKFLOW_PATH.read_text())
    assert isinstance(data, dict)
    return data


def _workflow_job_steps(
    workflow: dict[str, object], name: str
) -> list[dict[str, object]]:
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    job = jobs[name]
    assert isinstance(job, dict)
    steps = job["steps"]
    assert isinstance(steps, list)
    assert all(isinstance(step, dict) for step in steps)
    return steps


def _ci_job(name: str) -> dict[str, object]:
    jobs = _ci_workflow()["jobs"]
    assert isinstance(jobs, dict)
    job = jobs[name]
    assert isinstance(job, dict)
    return job


def _job_steps(name: str) -> list[dict[str, object]]:
    return _workflow_job_steps(_ci_workflow(), name)


def _job_run_commands(name: str) -> list[str]:
    return [str(step["run"]).strip() for step in _job_steps(name) if "run" in step]


def _contains_literal(value: object, literal: str) -> bool:
    if isinstance(value, str):
        return literal in value
    if isinstance(value, dict):
        return any(
            _contains_literal(key, literal) or _contains_literal(item, literal)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_literal(item, literal) for item in value)
    return False


# OMN-20768: audited dependency-only rotations in omnibase_core#1977.
# Canonicalize only these exact step pins; every other job field and unknown
# ref stays in the digest, including action identity and all execution options.
#
# OMN-21495 (K11 third_party_not_sha): the audited guard jobs moved their
# third-party actions from a major tag to the full commit sha. The sha is the
# same reviewed action, so each sha canonicalizes to the major tag the digests
# were taken at; no other field of a job changed (verified job by job).
AUDITED_ACTION_PIN_ROTATIONS = {
    "actions/checkout@v7.0.1": "actions/checkout@v7",
    "astral-sh/setup-uv@v10.3.0": "astral-sh/setup-uv@v7",
    "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1": "actions/checkout@v7",
    "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0": (
        "actions/setup-python@v7"
    ),
    "astral-sh/setup-uv@37802adc94f370d6bfd71619e3f0bf239e1f3b78": (
        "astral-sh/setup-uv@v7"
    ),
    "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9": (
        "actions/upload-artifact@v7"
    ),
}


def _canonical_audited_action_pins(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: AUDITED_ACTION_PIN_ROTATIONS.get(item, item)
            if key == "uses" and isinstance(item, str)
            else _canonical_audited_action_pins(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_canonical_audited_action_pins(item) for item in value]
    return value


def _execution_contract_digest(value: object) -> str:
    canonical = json.dumps(
        _canonical_audited_action_pins(value),
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return hashlib.sha256(canonical).hexdigest()


def _workflow_execution_surface(workflow: dict[str, object]) -> dict[str, object]:
    return {
        "env": workflow.get("env", {}),
        "defaults": workflow.get("defaults", {}),
    }


def _guard_job_contract_violations(
    workflow: dict[str, object], job_names: set[str] | None = None
) -> list[str]:
    """Return audited guard jobs whose complete job definition changed."""
    selected_names = (
        set(AUDITED_GUARD_JOB_EXECUTION_CONTRACTS) if job_names is None else job_names
    )
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        return sorted(selected_names)

    violations: list[str] = []
    for job_name in sorted(selected_names):
        job = jobs.get(job_name)
        expected_digest = AUDITED_GUARD_JOB_EXECUTION_CONTRACTS.get(job_name)
        if (
            not isinstance(job, dict)
            or expected_digest is None
            or _execution_contract_digest(job) != expected_digest
        ):
            violations.append(job_name)
    return violations


def _guard_contract_diagnostics(
    workflow: dict[str, object], violations: list[str]
) -> str:
    """Render expected and actual digests for an intentional contract update."""
    jobs = workflow.get("jobs")
    details = ["Audited guard job execution contract mismatch:"]
    for job_name in violations:
        expected = AUDITED_GUARD_JOB_EXECUTION_CONTRACTS.get(job_name, "<undeclared>")
        job = jobs.get(job_name) if isinstance(jobs, dict) else None
        actual = (
            _execution_contract_digest(job)
            if isinstance(job, dict)
            else "<missing-or-invalid-job>"
        )
        details.append(f"- {job_name}: expected={expected} actual={actual}")
    return "\n".join(details)


def _env_keys(container: dict[str, object]) -> set[str] | None:
    env = container.get("env", {})
    if not isinstance(env, dict):
        return None
    return {str(key) for key in env}


def _literal_no_dev_job_names(workflow: dict[str, object]) -> set[str]:
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        return set()
    return {
        str(job_name)
        for job_name, job in jobs.items()
        if _contains_literal(job, "--no-dev")
    }


def _no_dev_contract_violations(workflow: dict[str, object]) -> list[str]:
    """Return scopes that differ from the audited no-dev execution contract."""
    violations: set[str] = set()
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        return [WORKFLOW_CONTRACT_SCOPE]

    declared_jobs = set(NO_DEV_DIRECT_EXECUTABLES)
    discovered_jobs = _literal_no_dev_job_names(workflow)
    violations.update(declared_jobs.symmetric_difference(discovered_jobs))
    violations.update(_guard_job_contract_violations(workflow, declared_jobs))

    workflow_env_keys = _env_keys(workflow)
    if (
        workflow_env_keys is None
        or workflow_env_keys & FORBIDDEN_EXECUTION_ENV_KEYS
        or _execution_contract_digest(_workflow_execution_surface(workflow))
        != NO_DEV_WORKFLOW_EXECUTION_CONTRACT
    ):
        violations.add(WORKFLOW_CONTRACT_SCOPE)

    for job_name in declared_jobs:
        job = jobs.get(job_name)
        if not isinstance(job, dict):
            violations.add(job_name)
            continue

        job_env_keys = _env_keys(job)
        if job_env_keys is None or job_env_keys & FORBIDDEN_EXECUTION_ENV_KEYS:
            violations.add(job_name)

    return sorted(violations)


def _boundary_validation_step() -> dict[str, object]:
    job = _ci_job("boundary-validation")
    steps = job["steps"]

    assert isinstance(steps, list)
    for step in steps:
        if isinstance(step, dict) and "validate-boundaries" in str(
            step.get("uses", "")
        ):
            return step

    raise AssertionError("boundary-validation job must run validate-boundaries")


def test_parallel_unit_split_timeout_tolerates_self_hosted_runner_pressure() -> None:
    job = _ci_job("test-parallel")

    assert job["timeout-minutes"] >= 35


def test_full_suite_splits_use_the_same_committed_duration_record() -> None:
    """OMN-19615: runner-local cache hits must not change shard membership."""
    steps = _job_steps("test-parallel")
    full_suite = next(s for s in steps if s.get("name") == "Run pytest (full suite)")
    command = str(full_suite["run"])
    assert "--splitting-algorithm least_duration" in command
    assert "--durations-path config/test_durations.json" in command
    assert "--clean-durations" in command
    assert "--splits 40" in command
    smart = next(s for s in steps if s.get("name") == "Run pytest (smart selection)")
    assert "--splitting-algorithm least_duration" in str(smart["run"])
    assert "--durations-path config/test_durations.json" in str(smart["run"])
    assert not any(
        ".test_durations" in str(step.get("with", {}).get("path", "")) for step in steps
    )


def test_every_full_suite_shard_exports_its_measured_durations() -> None:
    steps = _job_steps("test-parallel")
    upload = next(s for s in steps if s.get("name") == "Upload test durations")
    assert upload["with"]["name"] == "test-durations-${{ matrix.split }}"
    assert upload["with"]["path"] == "config/test_durations.json"
    condition = str(upload["if"])
    assert "matrix.split == 1" not in condition
    assert "success()" in condition
    assert "vars.ENABLE_SMART_TESTS != 'true'" in condition
    assert "needs.detect-changes.outputs.is_full_suite == 'true'" in condition


def test_committed_durations_assign_an_unrecorded_test_exactly_once() -> None:
    record = WORKFLOW_PATH.parents[2] / "config" / "test_durations.json"
    durations = json.loads(record.read_text())
    assert durations
    omitted = next(iter(durations))
    nodeids = list(durations)
    del durations[omitted]
    items = cast(list[pytest.Item], [SimpleNamespace(nodeid=n) for n in nodeids])
    groups = LeastDurationAlgorithm()(40, items, durations)

    assigned = Counter(item.nodeid for group in groups for item in group.selected)
    assert assigned == Counter(nodeids)
    assert assigned[omitted] == 1
    assert all(group.selected for group in groups)
    # Recorded estimates can be balanced even with one missing timing. This
    # checks the algorithm only; AC1 still needs actual PR job wall times.
    times = [group.duration for group in groups]
    assert max(times) - min(times) <= max(durations.values())


@pytest.mark.parametrize("fault", [None, "missing", "duplicate", "invalid"])
def test_duration_merge_requires_all_shards_and_disjoint_measurements(
    tmp_path: Path, fault: str | None
) -> None:
    steps = _job_steps("shadow-compare")
    merge = next(s for s in steps if s.get("name") == "Merge full-suite durations")
    script = str(merge["run"]).split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    expected = {}
    for shard in range(1, 41):
        if fault == "missing" and shard == 40:
            continue
        nodeid = f"test_{shard}"
        if fault == "duplicate" and shard == 40:
            nodeid = "test_1"
        timing = -1 if fault == "invalid" and shard == 40 else shard / 10
        expected[nodeid] = timing
        path = tmp_path / "duration-artifacts" / f"test-durations-{shard}"
        path.mkdir(parents=True)
        (path / "test_durations.json").write_text(json.dumps({nodeid: timing}))

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if fault is None:
        assert result.returncode == 0, result.stderr
        assert json.loads((tmp_path / "test_durations.json").read_text()) == expected
    else:
        assert result.returncode != 0
        assert not (tmp_path / "test_durations.json").exists()


def test_docs_validation_timeout_tolerates_merge_queue_pressure() -> None:
    job = _ci_job("docs-validation")

    assert job["timeout-minutes"] >= 10


def test_pr_and_merge_queue_use_bounded_xdist_workers() -> None:
    data = yaml.safe_load(WORKFLOW_PATH.read_text())
    workers = data["env"]["PYTEST_XDIST_WORKERS"]

    assert "github.event_name == 'pull_request'" in workers
    assert "github.event_name == 'merge_group'" in workers
    assert "OMNI_PUBLIC_PR_PYTEST_XDIST_WORKERS || '1'" in workers
    assert "OMNI_MERGE_GROUP_PYTEST_XDIST_WORKERS || '2'" in workers


def test_trusted_full_matrix_uses_one_xdist_worker_per_shard() -> None:
    data = yaml.safe_load(WORKFLOW_PATH.read_text())
    workers = data["env"]["PYTEST_XDIST_WORKERS"]

    assert "OMNI_PYTEST_XDIST_WORKERS || '1'" in workers


def test_test_shards_restore_uv_cache_without_competing_to_save_it() -> None:
    setup_uv_steps = [
        step
        for step in _job_steps("test-parallel")
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]

    assert len(setup_uv_steps) == 1
    assert setup_uv_steps[0]["with"]["enable-cache"] is True
    assert setup_uv_steps[0]["with"]["save-cache"] is False


def test_audited_guard_jobs_match_complete_execution_contracts() -> None:
    workflow = _ci_workflow()
    expected_jobs = (
        set(STDLIB_ONLY_GUARD_COMMANDS)
        | set(DEPENDENCY_GUARD_PROFILES)
        | OTHER_AUDITED_GUARD_JOBS
    )
    violations = _guard_job_contract_violations(workflow)

    assert set(AUDITED_GUARD_JOB_EXECUTION_CONTRACTS) == expected_jobs
    assert violations == [], _guard_contract_diagnostics(workflow, violations)


@pytest.mark.parametrize(
    ("job_name", "expected_command"), STDLIB_ONLY_GUARD_COMMANDS.items()
)
def test_stdlib_only_guards_do_not_build_a_project_environment(
    job_name: str, expected_command: str
) -> None:
    steps = _job_steps(job_name)
    rendered = "\n".join(
        str(step.get("uses", "")) + "\n" + str(step.get("run", "")) for step in steps
    )

    assert "astral-sh/setup-uv" not in rendered
    assert "uv sync" not in rendered
    assert expected_command in rendered
    assert _ci_job(job_name)["timeout-minutes"] == 5


@pytest.mark.parametrize(
    "mutation",
    ["if-false", "continue-on-error", "mask-command-failure"],
)
def test_bare_guard_contract_rejects_advisory_or_masked_execution(
    mutation: str,
) -> None:
    workflow = copy.deepcopy(_ci_workflow())
    steps = _workflow_job_steps(workflow, "exports-validation")
    validation_step = next(
        step for step in steps if step.get("name") == "Validate __all__ exports"
    )

    if mutation == "if-false":
        validation_step["if"] = "${{ false }}"
    elif mutation == "continue-on-error":
        validation_step["continue-on-error"] = True
    else:
        run = validation_step.get("run")
        assert isinstance(run, str)
        validation_step["run"] = f"{run} || true"

    assert _guard_job_contract_violations(workflow) == ["exports-validation"]


def test_no_dev_contract_rejects_job_container_environment_injection() -> None:
    workflow = copy.deepcopy(_ci_workflow())
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    job = jobs["enum-governance"]
    assert isinstance(job, dict)
    job["container"] = {
        "image": "ubuntu:24.04",
        "env": {"PYTHONPATH": "${{ github.workspace }}/ci_injection"},
    }

    assert _guard_job_contract_violations(workflow) == ["enum-governance"]
    assert _no_dev_contract_violations(workflow) == ["enum-governance"]


@pytest.mark.parametrize(
    ("job_name", "expected_sync", "expected_timeout"),
    (
        (job_name, expected_sync, expected_timeout)
        for job_name, (
            expected_sync,
            expected_timeout,
        ) in DEPENDENCY_GUARD_PROFILES.items()
    ),
)
def test_dependency_guards_use_minimal_locked_sync_and_measured_budgets(
    job_name: str, expected_sync: str, expected_timeout: int
) -> None:
    job = _ci_job(job_name)
    setup_uv_steps = [
        step
        for step in _job_steps(job_name)
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]
    sync_commands = [
        command for command in _job_run_commands(job_name) if "uv sync" in command
    ]

    assert len(setup_uv_steps) == 1
    assert setup_uv_steps[0]["with"]["save-cache"] is False
    assert sync_commands == [expected_sync]
    assert "--all-extras" not in sync_commands[0]
    assert job["timeout-minutes"] == expected_timeout


def test_no_dev_execution_surface_matches_declared_contract() -> None:
    workflow = _ci_workflow()

    assert _literal_no_dev_job_names(workflow) == set(NO_DEV_DIRECT_EXECUTABLES)
    for job_name in NO_DEV_DIRECT_EXECUTABLES:
        assert all(("run" in step) ^ ("uses" in step) for step in _job_steps(job_name))
    assert _no_dev_contract_violations(workflow) == []


@pytest.mark.parametrize(
    ("job_name", "expected_executable"), NO_DEV_DIRECT_EXECUTABLES.items()
)
def test_no_dev_jobs_sync_once_then_use_direct_environment_executable(
    job_name: str, expected_executable: str
) -> None:
    run_steps = _job_run_commands(job_name)
    run_lines = [
        line.strip()
        for run_step in run_steps
        for line in run_step.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    sync_lines = [line for line in run_lines if line.startswith("uv sync")]
    direct_lines = [line for line in run_lines if line.startswith(".venv/bin/")]

    assert sync_lines == ["uv sync --frozen --no-dev"]
    assert all("uv run" not in run_step for run_step in run_steps)
    assert len(direct_lines) == 1
    assert direct_lines[0].startswith(f"{expected_executable} ")


def _workflow_with_enum_execution(run: str) -> dict[str, object]:
    workflow = copy.deepcopy(_ci_workflow())
    steps = _workflow_job_steps(workflow, "enum-governance")
    execution_step = next(
        step for step in steps if step.get("name") == "Run enum governance validator"
    )
    execution_step["run"] = run
    return workflow


@pytest.mark.parametrize(
    "opaque_execution",
    [
        'UV_BIN=uv\nif true; then "$UV_BIN" --offline run python; fi',
        'UV_BIN=uv\n/usr/bin/time "$UV_BIN" --offline run python',
        'UV_BIN=uv\nfind . -maxdepth 0 -exec "$UV_BIN" --offline run python \\;',
        "builtin eval 'uv --offline run python'",
        "if true; then eval 'uv --offline run python'; fi",
        "builtin source /dev/stdin <<'SCRIPT'\nuv --offline run python\nSCRIPT",
        "if true; then source /dev/stdin <<'SCRIPT'\nuv --offline run python\nSCRIPT\nfi",
        "env -S 'uv --offline sync --frozen'",
        "bash scripts/ci/hidden-uv.sh",
        "bash /dev/stdin <<'SCRIPT'\nuv --offline run python\nSCRIPT",
        "if true; then dash -c 'uv --offline run python'; fi",
    ],
)
def test_no_dev_contract_rejects_reviewer_execution_evasions(
    opaque_execution: str,
) -> None:
    assert _no_dev_contract_violations(
        _workflow_with_enum_execution(opaque_execution)
    ) == ["enum-governance"]


def test_no_dev_contract_rejects_plain_uv_run() -> None:
    workflow = _workflow_with_enum_execution(
        "uv run python -m omnibase_core.validation.checker_enum_governance"
    )

    assert _no_dev_contract_violations(workflow) == ["enum-governance"]


def test_no_dev_contract_rejects_custom_action_step() -> None:
    workflow = copy.deepcopy(_ci_workflow())
    steps = _workflow_job_steps(workflow, "enum-governance")
    steps.append(
        {
            "name": "Opaque dependency action",
            "uses": "example/hidden-uv@0123456789abcdef",
            "with": {"command": "sync --frozen"},
        }
    )

    assert _no_dev_contract_violations(workflow) == ["enum-governance"]


@pytest.mark.parametrize("scope", ["workflow", "job"])
@pytest.mark.parametrize("env_name", ["BASH_ENV", "ENV", "PATH"])
def test_no_dev_contract_forbids_execution_environment_indirection(
    scope: str, env_name: str
) -> None:
    workflow = copy.deepcopy(_ci_workflow())
    if scope == "workflow":
        target = workflow
    else:
        jobs = workflow["jobs"]
        assert isinstance(jobs, dict)
        target = jobs["enum-governance"]
        assert isinstance(target, dict)
    env = target.setdefault("env", {})
    assert isinstance(env, dict)
    env[env_name] = "/tmp/opaque-execution-hook"

    expected = [WORKFLOW_CONTRACT_SCOPE] if scope == "workflow" else ["enum-governance"]
    assert _no_dev_contract_violations(workflow) == expected


@pytest.mark.parametrize("scope", ["workflow", "job"])
def test_no_dev_contract_rejects_any_inherited_env_change(scope: str) -> None:
    workflow = copy.deepcopy(_ci_workflow())
    if scope == "workflow":
        target = workflow
    else:
        jobs = workflow["jobs"]
        assert isinstance(jobs, dict)
        target = jobs["enum-governance"]
        assert isinstance(target, dict)
    env = target.setdefault("env", {})
    assert isinstance(env, dict)
    env["AUDITED_CONTEXT"] = "changed"

    expected = [WORKFLOW_CONTRACT_SCOPE] if scope == "workflow" else ["enum-governance"]
    assert _no_dev_contract_violations(workflow) == expected


@pytest.mark.parametrize("scope", ["workflow", "job"])
def test_no_dev_contract_rejects_default_shell_changes(scope: str) -> None:
    workflow = copy.deepcopy(_ci_workflow())
    if scope == "workflow":
        target = workflow
    else:
        jobs = workflow["jobs"]
        assert isinstance(jobs, dict)
        target = jobs["enum-governance"]
        assert isinstance(target, dict)
    target["defaults"] = {"run": {"shell": "bash -c 'source /tmp/hook; {0}'"}}

    expected = [WORKFLOW_CONTRACT_SCOPE] if scope == "workflow" else ["enum-governance"]
    assert _no_dev_contract_violations(workflow) == expected


@pytest.mark.parametrize("step_field", ["env", "with"])
def test_no_dev_contract_rejects_step_env_and_with_changes(
    step_field: str,
) -> None:
    workflow = copy.deepcopy(_ci_workflow())
    steps = _workflow_job_steps(workflow, "enum-governance")
    if step_field == "env":
        execution_step = next(
            step
            for step in steps
            if step.get("name") == "Run enum governance validator"
        )
        execution_step["env"] = {"UV_BIN": "uv"}
    else:
        setup_step = next(
            step
            for step in steps
            if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
        )
        setup_with = setup_step["with"]
        assert isinstance(setup_with, dict)
        setup_with["version"] = "9.9.9"

    assert _no_dev_contract_violations(workflow) == ["enum-governance"]


def test_no_dev_contract_rejects_step_reordering() -> None:
    workflow = copy.deepcopy(_ci_workflow())
    steps = _workflow_job_steps(workflow, "enum-governance")
    steps[0], steps[1] = steps[1], steps[0]

    assert _no_dev_contract_violations(workflow) == ["enum-governance"]


@pytest.mark.parametrize(
    "later_sync",
    ["uv sync --frozen", "uv sync --frozen --no-dev"],
)
def test_no_dev_contract_rejects_any_later_sync(later_sync: str) -> None:
    workflow = copy.deepcopy(_ci_workflow())
    steps = _workflow_job_steps(workflow, "enum-governance")
    steps.append({"name": "Later dependency sync", "run": later_sync})

    assert _no_dev_contract_violations(workflow) == ["enum-governance"]


def test_no_dev_contract_rejects_undeclared_safe_no_dev_job() -> None:
    workflow = copy.deepcopy(_ci_workflow())
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    jobs["future-no-dev-job"] = {
        "steps": [
            {"run": "uv sync --frozen --no-dev"},
            {"run": ".venv/bin/python -m example"},
        ]
    }

    assert _no_dev_contract_violations(workflow) == ["future-no-dev-job"]


def test_no_dev_contract_rejects_renamed_no_dev_job() -> None:
    workflow = copy.deepcopy(_ci_workflow())
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    jobs["renamed-enum-governance"] = jobs.pop("enum-governance")

    assert _no_dev_contract_violations(workflow) == [
        "enum-governance",
        "renamed-enum-governance",
    ]


def test_five_minute_job_set_is_dependency_free_and_count_locked() -> None:
    data = yaml.safe_load(WORKFLOW_PATH.read_text())
    five_minute_jobs = {
        job_name
        for job_name, job in data["jobs"].items()
        if job.get("timeout-minutes") == 5
    }

    assert five_minute_jobs == EXPECTED_FIVE_MINUTE_JOBS


def test_cross_repo_boundary_validation_job_is_blocking() -> None:
    job = _ci_job("boundary-validation")

    assert "continue-on-error" not in job


def test_cross_repo_boundary_validation_action_is_not_warn_only() -> None:
    step = _boundary_validation_step()

    assert "continue-on-error" not in step
    assert step["with"]["checks"] == "boundary-parity"
    assert step["with"]["warn-only"] == "false"


_BOUNDARY_ACTION = "OmniNode-ai/omnibase_core/.github/actions/validate-boundaries"
_BOUNDARY_REPOS = {
    "omniclaude",
    "omnidash",
    "omniintelligence",
    "omnibase_infra",
    "omnibase_core",
    "omnimemory",
    "omnimarket",
}
# The audited action is a dev-merge tag (OMN-21495, K11) of a commit that
# descends from #1972, which removed the change-control boundary. Audit the
# action pin and its exact clone list together, so neither an unknown action
# nor a missing peer is admitted.
_AUDITED_BOUNDARY_ACTION_REPOS = {
    f"{_BOUNDARY_ACTION}@dev-20261018063522-d6ebe6afe7b5": _BOUNDARY_REPOS,
}
# A clone list that differs from the audited one: it still names the retired
# change-control repository.
_MISMATCHED_BOUNDARY_REPOS = _BOUNDARY_REPOS | {"onex_change_control"}


def _assert_boundary_repo_contract(step: dict[str, object]) -> None:
    uses = step["uses"]
    assert isinstance(uses, str)
    assert uses in _AUDITED_BOUNDARY_ACTION_REPOS, "unreviewed boundary action"
    inputs = step["with"]
    assert isinstance(inputs, dict)
    raw_repos = inputs["repos"]
    assert isinstance(raw_repos, str)
    repos = [repo.strip() for repo in raw_repos.split(",")]
    assert len(repos) == len(set(repos)), "duplicate boundary repository"
    assert set(repos) == _AUDITED_BOUNDARY_ACTION_REPOS[uses]


def test_cross_repo_boundary_validation_clones_all_boundary_repos() -> None:
    _assert_boundary_repo_contract(_boundary_validation_step())


@pytest.mark.parametrize("uses", sorted(_AUDITED_BOUNDARY_ACTION_REPOS))
def test_boundary_repo_contract_accepts_reviewed_pin_and_clone_list(uses: str) -> None:
    step = copy.deepcopy(_boundary_validation_step())
    step["uses"] = uses
    step["with"]["repos"] = ",".join(sorted(_AUDITED_BOUNDARY_ACTION_REPOS[uses]))

    _assert_boundary_repo_contract(step)


@pytest.mark.parametrize(
    ("uses", "missing_repo"),
    [
        (uses, repo)
        for uses, repos in sorted(_AUDITED_BOUNDARY_ACTION_REPOS.items())
        for repo in sorted(repos)
    ],
)
def test_boundary_repo_contract_refuses_every_missing_peer(
    uses: str, missing_repo: str
) -> None:
    step = copy.deepcopy(_boundary_validation_step())
    step["uses"] = uses
    step["with"]["repos"] = ",".join(
        sorted(_AUDITED_BOUNDARY_ACTION_REPOS[uses] - {missing_repo})
    )

    with pytest.raises(AssertionError):
        _assert_boundary_repo_contract(step)


@pytest.mark.parametrize("uses", sorted(_AUDITED_BOUNDARY_ACTION_REPOS))
def test_boundary_repo_contract_refuses_mismatched_clone_list(uses: str) -> None:
    step = copy.deepcopy(_boundary_validation_step())
    step["uses"] = uses
    step["with"]["repos"] = ",".join(sorted(_MISMATCHED_BOUNDARY_REPOS))

    with pytest.raises(AssertionError):
        _assert_boundary_repo_contract(step)


@pytest.mark.parametrize(
    "uses",
    [
        f"{_BOUNDARY_ACTION}@unreviewed",
        next(iter(_AUDITED_BOUNDARY_ACTION_REPOS)).replace("OmniNode-ai", "unreviewed"),
    ],
)
def test_boundary_repo_contract_refuses_unreviewed_action(uses: str) -> None:
    step = copy.deepcopy(_boundary_validation_step())
    step["uses"] = uses

    with pytest.raises(AssertionError, match="unreviewed boundary action"):
        _assert_boundary_repo_contract(step)


def test_boundary_repo_contract_refuses_duplicate_peer() -> None:
    step = copy.deepcopy(_boundary_validation_step())
    step["with"]["repos"] += ",omniclaude"

    with pytest.raises(AssertionError, match="duplicate boundary repository"):
        _assert_boundary_repo_contract(step)


def test_ci_summary_is_hosted_no_needs_poller() -> None:
    job = _ci_job("ci-summary")

    assert "needs" not in job
    assert job["runs-on"] == "ubuntu-latest"
    assert job["if"] == "always()"
    assert any(
        "scripts/ci/ci_summary_gate.py" in str(step.get("run", ""))
        for step in job["steps"]
        if isinstance(step, dict)
    )


_TIMEOUT_METHOD_RE = re.compile(r"--timeout-method=(\S+)")


def _has_pytest_token(run: str) -> bool:
    """True when a non-comment line of the run script invokes pytest."""
    return any(
        token == "pytest" or token.endswith("/pytest")
        for line in run.splitlines()
        if not line.lstrip().startswith("#")
        for token in line.split()
    )


def _all_workflow_run_commands() -> list[tuple[str, str, str]]:
    """Every ``(workflow file, job, run script)`` triple in .github/workflows."""
    commands: list[tuple[str, str, str]] = []
    for path in sorted(WORKFLOW_PATH.parent.glob("*.yml")) + sorted(
        WORKFLOW_PATH.parent.glob("*.yaml")
    ):
        data = yaml.safe_load(path.read_text())
        if not isinstance(data, dict):
            continue
        jobs = data.get("jobs")
        if not isinstance(jobs, dict):
            continue
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            for step in steps:
                if isinstance(step, dict) and "run" in step:
                    commands.append((path.name, str(job_name), str(step["run"])))
    return commands


def test_no_workflow_pytest_invocation_uses_thread_timeout_method() -> None:
    """OMN-16348: every ``--timeout-method`` in any workflow must be ``signal``.

    OMN-15977 banned pytest-timeout's ``thread`` method: its watcher thread
    fires only when the GIL is released, so a CPU-bound pure-Python runaway
    holds the GIL continuously and the declared ``--timeout`` ceiling silently
    never fires (the config behind the 2026-08-12 46/53-minute pre-push
    runaways that needed manual SIGKILL). The ban was originally enforced
    per-file (``pyproject.toml`` addopts + the pre-push hook) and missed
    ci.yml, whose explicit CLI flag overrides the addopts ``signal`` default.
    This assertion is per-invocation-surface — the OMN-15977 guards were
    per-file, which is exactly why a third surface stayed invisible — so it
    scans every run step of every workflow file: none may pass
    ``--timeout-method=`` with any value other than ``signal``.
    """
    commands = _all_workflow_run_commands()

    # Positive control: the scanner must actually be seeing ci.yml's pytest
    # steps — an empty scan would vacuously pass while enforcing nothing.
    assert any(
        source == WORKFLOW_PATH.name and _has_pytest_token(run)
        for source, _, run in commands
    )

    violations = [
        f"{source}::{job}: {line.strip()}"
        for source, job, run in commands
        for line in run.splitlines()
        for method in _TIMEOUT_METHOD_RE.findall(line)
        if method != "signal"
    ]
    assert violations == [], (
        "workflow passes a non-signal --timeout-method (banned by OMN-15977; "
        "the explicit CLI flag overrides the addopts signal default): "
        f"{violations}"
    )


# OMN-19614: concurrency cancels superseded pull_request runs; merge_group keeps
# its per-batch-commit group; push, schedule and dispatch never cancel.
def _render_concurrency_expression(expression: str, context: dict[str, str]) -> str:
    """Evaluate the two concurrency expressions for one event, by substitution.

    The expressions are small and fixed; this resolves them for the event
    shapes GitHub delivers so the test pins behaviour, not spelling.
    """
    event = context["github.event_name"]
    if "format('pr-{0}', github.event.pull_request.number)" in expression:
        key = (
            f"pr-{context['github.event.pull_request.number']}"
            if event == "pull_request"
            else context["github.ref"]
        )
        return f"{context['github.workflow']}-{key}"
    raise AssertionError(f"unrecognised concurrency group expression: {expression}")


def test_concurrency_group_is_keyed_on_pr_number_for_pull_requests() -> None:
    concurrency = _ci_workflow()["concurrency"]
    assert isinstance(concurrency, dict)
    group = str(concurrency["group"])
    base = {"github.workflow": "CI", "github.event.pull_request.number": ""}

    pr_a = _render_concurrency_expression(
        group,
        {
            **base,
            "github.event_name": "pull_request",
            "github.ref": "refs/pull/17/merge",
            "github.event.pull_request.number": "17",
        },
    )
    queue = _render_concurrency_expression(
        group,
        {
            **base,
            "github.event_name": "merge_group",
            "github.ref": "refs/heads/gh-readonly-queue/dev/pr-17-abc",
        },
    )
    push = _render_concurrency_expression(
        group,
        {**base, "github.event_name": "push", "github.ref": "refs/heads/dev"},
    )

    assert pr_a == "CI-pr-17"
    # merge_group stays per batch commit (OMN-12445): never shares a PR group.
    assert queue == "CI-refs/heads/gh-readonly-queue/dev/pr-17-abc"
    assert push == "CI-refs/heads/dev"


def test_concurrency_cancels_only_pull_request_and_merge_group_runs() -> None:
    concurrency = _ci_workflow()["concurrency"]
    assert isinstance(concurrency, dict)
    cancel = str(concurrency["cancel-in-progress"])

    assert "github.event_name == 'pull_request'" in cancel
    assert "github.event_name == 'merge_group'" in cancel
    for event in ("push", "schedule", "workflow_dispatch"):
        assert event not in cancel, f"{event} runs must never be cancelled"


def test_edited_does_not_trigger_main_ci_omn26830() -> None:
    """A description or title edit must not restart main CI (OMN-26830)."""
    pr_trigger = _ci_workflow()[True]["pull_request"]
    assert isinstance(pr_trigger, dict)
    assert "edited" not in pr_trigger["types"]


def test_description_reading_gate_keeps_its_own_edited_workflow_omn26830() -> None:
    """The description-reading gate alone runs on edited: own file, group, budget, required check."""
    root = Path(__file__).resolve().parents[3]
    workflows = root / ".github" / "workflows"
    # A description edit starts only the description gate: main CI must not
    # list edited (this is what fails at the pre-change merge base).
    assert "edited" not in _ci_workflow()[True]["pull_request"]["types"]
    budget = yaml.safe_load(
        (
            root / "architecture-handshakes" / "pull-request-workflow-budget.yaml"
        ).read_text(encoding="utf-8")
    )
    assert "call-repo-evidence-gate.yml" in yaml.safe_dump(budget)
    required = yaml.safe_load(
        (root / ".github" / "required-checks.yaml").read_text(encoding="utf-8")
    )
    assert "repo-evidence / dod-verify" in yaml.safe_dump(required)
    gate = yaml.safe_load(
        (workflows / "call-repo-evidence-gate.yml").read_text(encoding="utf-8")
    )
    assert "edited" in gate[True]["pull_request"]["types"]
    assert "${{ github.workflow }}" in gate["concurrency"]["group"]
    assert gate["concurrency"]["cancel-in-progress"] is True


def test_description_edit_starts_only_the_description_gate_omn26830() -> None:
    """AC3 structural form: of the workflows that list edited, main CI is not one."""
    workflows = Path(__file__).resolve().parents[3] / ".github" / "workflows"
    assert "edited" not in _ci_workflow()[True]["pull_request"]["types"]
    gate = yaml.safe_load(
        (workflows / "call-repo-evidence-gate.yml").read_text(encoding="utf-8")
    )
    assert "edited" in gate[True]["pull_request"]["types"]


@pytest.mark.parametrize(
    ("job_name", "required_force_full"),
    [
        (
            "detect-secrets",
            {
                ".secrets.baseline",
                ".github/workflows/ci.yml",
                "scripts/ci/ci_scan_scope.py",
            },
        ),
        (
            "aislop-patterns",
            {
                "src/omnibase_core/nodes/node_ai_slop_check_compute/*",
                "src/omnibase_core/models/nodes/ai_slop_check/*",
                ".onex/aislop-rules.yaml",
                "src/omnibase_core/contracts/aislop_default_rules.yaml",
                "src/omnibase_core/validation/aislop_rule_loader.py",
                "src/omnibase_core/models/validation/model_aislop_*.py",
                "uv.lock",
                ".github/workflows/ci.yml",
                "scripts/ci/ci_scan_scope.py",
            },
        ),
    ],
)
def test_diff_scoped_validators_keep_their_full_tree_fallbacks(
    job_name: str, required_force_full: set[str]
) -> None:
    steps = _job_steps(job_name)
    checkout = next(
        step
        for step in steps
        if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    # Depth 2 is what lets the helper see the merge commit's two parents.
    assert checkout["with"]["fetch-depth"] == 2

    scope_step = next(step for step in steps if step.get("name") == "Decide scan scope")
    run = str(scope_step["run"])
    assert "python3 scripts/ci/ci_scan_scope.py" in run
    assert '--event "$EVENT_NAME"' in run
    assert '--pr-head-sha "$PR_HEAD_SHA"' in run
    env = scope_step["env"]
    assert env["EVENT_NAME"] == "${{ github.event_name }}"
    assert env["PR_HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"
    declared = set(re.findall(r"--force-full '([^']+)'", run))
    assert required_force_full <= declared

    # The scan reads the scoped list, never an unscoped git ls-files.
    scan_runs = [
        str(step["run"]) for step in steps if "run" in step and step is not scope_step
    ]
    assert not any("git ls-files" in scan for scan in scan_runs)
    out_file = re.search(r'--out "(\$RUNNER_TEMP/[\w-]+)"', run)
    assert out_file is not None
    assert any(out_file.group(1) in scan for scan in scan_runs)


def test_audited_pin_rotations_preserve_complete_job_guards() -> None:
    workflow = cast(dict[str, object], _canonical_audited_action_pins(_ci_workflow()))
    rotations = {old: new for new, old in AUDITED_ACTION_PIN_ROTATIONS.items()}
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    rotated = 0
    for name in AUDITED_GUARD_JOB_EXECUTION_CONTRACTS:
        for step in _workflow_job_steps(workflow, name):
            uses = step.get("uses")
            if isinstance(uses, str) and uses in rotations:
                step["uses"] = rotations[uses]
                rotated += 1
    assert rotated > 0
    assert _guard_job_contract_violations(workflow) == []
    assert _no_dev_contract_violations(workflow) == []

    step = _workflow_job_steps(workflow, "exports-validation")[0]
    assert str(step["uses"]).startswith("actions/checkout@")
    step["uses"] = "actions/checkout@unreviewed"
    assert _guard_job_contract_violations(workflow) == ["exports-validation"]
    step["uses"] = "unreviewed/checkout@v7.0.1"
    assert _guard_job_contract_violations(workflow) == ["exports-validation"]
    step["uses"] = "actions/checkout@v7.0.1"
    step["continue-on-error"] = True
    assert _guard_job_contract_violations(workflow) == ["exports-validation"]
