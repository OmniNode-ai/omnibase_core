# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-20543 AC4: the Postgres export step retries, and says what it saw when it fails.

The step ran one 1-second connect per candidate address and failed two jobs whose
service container had already been reported healthy. These tests run the step's
own shell script from the workflow file.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(shutil.which("bash") is None, reason="bash is required"),
]

WORKFLOW_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "receipt-gate.yml"
)
STEP_NAME = "Export the Postgres service to the bound tests"
WINDOW_INPUT = "postgres-connect-window-seconds"
ATTEMPT_INPUT = "postgres-connect-attempt-seconds"
# Slowest container start to "healthy" read from the two failing job logs.
SLOWEST_MEASURED_START_SECONDS = 7.3
# The kernel retransmits an unanswered first SYN after this long.
INITIAL_SYN_RETRANSMIT_SECONDS = 1.0
CONTAINER_ID = "0123456789ab"
CONTAINER_STATE = "status=running health=healthy exit=0"


def _workflow() -> dict[Any, Any]:
    data = yaml.safe_load(WORKFLOW_PATH.read_text())
    assert isinstance(data, dict)
    return data


def _step() -> dict[str, Any]:
    for step in _workflow()["jobs"]["dod-verify"]["steps"]:
        if step.get("name") == STEP_NAME:
            return dict(step)
    raise AssertionError(f"step {STEP_NAME!r} not found in dod-verify")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _run_step(
    tmp_path: Path, port: int, window: str
) -> tuple[subprocess.CompletedProcess[str], Path]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker = fake_bin / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        f'[ "$1" = inspect ] && echo "{CONTAINER_STATE}"\n'
        '[ "$1" = logs ] && echo "database system is ready to accept connections"\n'
        "exit 0\n"
    )
    docker.chmod(0o755)
    python_dir = Path(str(shutil.which("python3"))).parent
    github_env = tmp_path / "github_env"
    completed = subprocess.run(
        ["bash", "-c", _step()["run"]],
        env={
            "PATH": os.pathsep.join(
                [str(fake_bin), str(python_dir), "/usr/bin", "/bin"]
            ),
            "POSTGRES_PORT": str(port),
            "POSTGRES_CONTAINER_ID": CONTAINER_ID,
            "POSTGRES_CONNECT_WINDOW_SECONDS": window,
            "POSTGRES_CONNECT_ATTEMPT_SECONDS": "1",
            "GITHUB_ENV": str(github_env),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=45,
    )
    return completed, github_env


def test_postgres_export_reaches_a_service_that_listens_after_the_first_attempt(
    tmp_path: Path,
) -> None:
    port = _free_port()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    stop = threading.Event()

    def listen_late() -> None:
        if not stop.wait(2.0):
            listener.bind(("127.0.0.1", port))
            listener.listen(8)

    thread = threading.Thread(target=listen_late)
    thread.start()
    try:
        completed, github_env = _run_step(tmp_path, port, window="20")
    finally:
        stop.set()
        thread.join()
        listener.close()
    assert completed.returncode == 0, completed.stdout + completed.stderr
    exported = github_env.read_text().splitlines()
    assert "INTEGRATION_POSTGRES_HOST=127.0.0.1" in exported
    assert f"INTEGRATION_POSTGRES_PORT={port}" in exported
    # A late success still records what failed first.
    assert f"127.0.0.1:{port}" in completed.stderr


def test_postgres_export_failure_names_host_port_and_container_state(
    tmp_path: Path,
) -> None:
    port = _free_port()
    completed, github_env = _run_step(tmp_path, port, window="2")
    assert completed.returncode != 0, completed.stdout + completed.stderr
    assert "could not reach the Postgres service" in completed.stderr
    assert f"127.0.0.1:{port}" in completed.stderr
    assert "Connection refused" in completed.stderr
    assert CONTAINER_ID in completed.stderr
    assert CONTAINER_STATE in completed.stderr
    assert not github_env.exists()


def test_postgres_export_waits_are_declared_inputs_sized_from_measurement() -> None:
    workflow = _workflow()
    # PyYAML reads the bare `on:` key as the boolean True.
    inputs = workflow.get(True, workflow.get("on"))["workflow_call"]["inputs"]
    assert float(inputs[WINDOW_INPUT]["default"]) >= SLOWEST_MEASURED_START_SECONDS
    assert float(inputs[ATTEMPT_INPUT]["default"]) > INITIAL_SYN_RETRANSMIT_SECONDS
    env = _step()["env"]
    assert env["POSTGRES_CONNECT_WINDOW_SECONDS"] == f"${{{{ inputs.{WINDOW_INPUT} }}}}"
    assert env["POSTGRES_CONNECT_ATTEMPT_SECONDS"] == (
        f"${{{{ inputs.{ATTEMPT_INPUT} }}}}"
    )
    assert env["POSTGRES_CONTAINER_ID"] == "${{ job.services.postgres.id }}"
