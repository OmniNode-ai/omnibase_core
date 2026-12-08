# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""The one way the customer onex commands built into omnibase_core fail (OMN-26620 AC169).

A failure shows one plain sentence, what is wrong and then the fix. The raw text behind it
(an exception's text, an errno, a path, another program's output) is never shown: it is
redacted into ~/.onex/logs/onex.log. A path onex names itself is shown as ~/..., never with
the person's home folder spelled out.
"""

from __future__ import annotations

import functools
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, ParamSpec, TypeVar

import click

_REINSTALL = "Fix: run `uv tool install --reinstall omninode-onex`."

#: What a doctor check may raise and still be shown as the plain "could not finish" result.
CHECK_FAULTS = (
    OSError,
    ValueError,
    TypeError,
    RuntimeError,
    LookupError,
    AttributeError,
    ImportError,
    subprocess.SubprocessError,
)

_P = ParamSpec("_P")
_R = TypeVar("_R")
_log_file = "onex.log"
_placeholder = "REDACTED"

_WORDS: dict[str, str] = {
    "validate_no_folder": (
        "onex validate has no folder to check. "
        "Fix: name one, for example onex validate src/."
    ),
    "validate_folder_missing": (
        "onex validate cannot find that folder. "
        "Fix: check the spelling and run the command again."
    ),
    "validate_failed": (
        "onex validate could not finish. "
        "Fix: run onex doctor, then try again. Support can read ~/.onex/logs/onex.log."
    ),
    "info_packages": (
        "onex CLI could not list the installed onex packages. Fix: run onex doctor."
    ),
    "command_load": ("The onex {command_name} command could not start. " + _REINSTALL),
    "node_unknown": (
        "onex does not know a node called {item}. Known nodes: {known}. "
        "Fix: use one of them."
    ),
    "node_duplicate": (
        "Two installed packages both provide a node called {item}. "
        "Fix: remove one of them, then run the command again."
    ),
    "node_unresolved": (
        "onex could not find the code of the node {item}. " + _REINSTALL
    ),
    "node_no_contract": (
        "The node {item} has no contract file where onex expects it. "
        "Fix: pass --contract with the contract file."
    ),
    "init_config_exists": (
        "{config} already exists. "
        "Fix: run onex init --user-config --force to overwrite it."
    ),
    "init_config_unreadable": (
        "onex CLI cannot update {config}. "
        "Fix: fix or move that file, then run onex init --user-config --force again."
    ),
    "init_folder_exists": (
        "The folder {item} already exists and is not empty. "
        "Fix: choose a different project name, or empty that folder."
    ),
    "init_write": (
        "onex init could not write its files. "
        "Fix: check that you can write to this folder, then run it again."
    ),
    "new_not_in_project": (
        "This folder is not inside an onex project. "
        "Fix: run onex init first, or point --project-root at an onex project."
    ),
    "new_no_package": (
        "This project has no Python package under src/. "
        "Fix: run onex init first, or point --project-root at an onex project."
    ),
    "new_exists": (
        "A node named {item} already exists in this project. "
        "Fix: choose a different node name."
    ),
    "doctor_crashed": (
        "This check could not finish. Fix: Run `uv tool install --reinstall omninode-onex`."
    ),
    "doctor_kafka_port": (
        "The configured message-bus address has a port that is not a number. "
        "Fix: set the message-bus address again with a number after the colon."
    ),
    "doctor_kafka_down": (
        "Redpanda not reachable. "
        "Fix: start it, or check the message-bus address, then run onex doctor again."
    ),
    "new_write": (
        "onex new could not write the node files. "
        "Fix: check that you can write to this project, then run it again."
    ),
}

_CRED_WORDS = (
    r"(?:password|passwd|secret|api[_-]?key|apikey|access[_-]?key|private[_-]?key|"
    r"token|authorization|credential)"
)
# A name that holds a credential word anywhere in it: LINEAR_API_KEY, MY_SECRET_TOKEN, password.
_NAME = rf"[A-Za-z0-9_.-]*{_CRED_WORDS}[A-Za-z0-9_.-]*"
_ASSIGNED = re.compile(rf"(?i)\b({_NAME})(\s*[:=]\s*)(?:Bearer\s+)?[^\s,;'\"\]]+")
# --password value, --api-key value (the value is the next word).
_FLAG_VALUE = re.compile(rf"(?i)(--{_NAME}\s+)(?!-)[^\s'\"]+")
# the user-and-secret part of an address, before the host
_SLASHES = "/" * 2
_USERINFO = re.compile(rf"([A-Za-z][A-Za-z0-9+.-]*:{_SLASHES}[^/\s:@]+:)[^@\s/]+(@)")
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_PREFIXED = re.compile(r"\b(?:sk|lin_api|ghp|gho|xox[bap])[-_][A-Za-z0-9_-]{8,}")


def redact(text: str) -> str:
    """Remove credential-shaped text before it is written to the log."""
    text = _USERINFO.sub(rf"\1{_placeholder}\2", text)
    text = _FLAG_VALUE.sub(rf"\1{_placeholder}", text)
    text = _ASSIGNED.sub(rf"\1\2{_placeholder}", text)
    return _PREFIXED.sub(_placeholder, _BEARER.sub(_placeholder, text))


def say(name: str, **values: object) -> str:
    """The onex sentence called ``name``, with its values filled in."""
    shown = {k: shown_path(v) if isinstance(v, Path) else v for k, v in values.items()}
    return _WORDS[name].format(**shown)


def _home() -> Path:
    return Path("~").expanduser()


def shown_path(path: Path) -> str:
    """A path as a failure sentence may show it: from the home folder, else its name only."""
    try:
        return "~/" + path.relative_to(_home()).as_posix()
    except ValueError:
        return path.name


def log_detail(command: str, detail: str) -> None:
    """Keep the raw text for support, redacted. A log that cannot be written is skipped."""
    path = _home() / ".onex" / "logs" / _log_file
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            stamp = datetime.now(UTC).isoformat()
            handle.write(f"{stamp} {command}\n{redact(detail)}\n")
    except OSError:
        return


def failure(
    name: str, *, command: str, detail: str = "", **values: object
) -> click.ClickException:
    """Log ``detail`` and return the exception that stops the command with sentence ``name``."""
    if detail:
        log_detail(command, detail)
    return click.ClickException(say(name, **values))


def node_failure(
    name: str, node: str, detail: str = "", **values: object
) -> click.ClickException:
    """The failure of onex run-node's contract lookup for ``node``: one plain sentence."""
    return failure(name, command="run-node", detail=detail, item=repr(node), **values)


def crashed_check_result(check: Any, error: BaseException) -> Any:
    """A doctor check that crashed: the plain result, with what it raised kept in the log."""
    from omnibase_core.enums.enum_health_status_value import EnumHealthStatusValue
    from omnibase_core.models.doctor.model_doctor_check_result import (
        ModelDoctorCheckResult,
    )

    log_detail("doctor", f"{check.check_id}: {type(error).__name__}: {error}")
    return ModelDoctorCheckResult(
        name=check.check_name,
        category=check.category,
        status=EnumHealthStatusValue.UNHEALTHY,
        message=say("doctor_crashed"),
    )


def require_folders(command: str, folders: tuple[Path, ...]) -> None:
    """Stop the command in plain words when a named folder is not a folder."""
    for folder in folders:
        if not folder.is_dir():
            raise failure(
                "validate_folder_missing", command=command, detail=str(folder)
            )


def load_failure(error: Exception, name: str, operator: bool) -> NoReturn:
    """Stop with the plain sentence when command ``name`` cannot load; the operator sees the full error."""
    if operator:
        raise error
    detail = f"{type(error).__name__}: {error}"
    raise failure(
        "command_load", command=name, detail=detail, command_name=name
    ) from error


def plain_on_os_error(
    name: str, *, command: str
) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    """Wrap a command so a file or folder it cannot write fails in the sentence ``name``."""

    def decorate(func: Callable[_P, _R]) -> Callable[_P, _R]:
        @functools.wraps(func)
        def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            try:
                return func(*args, **kwargs)
            except OSError as exc:
                detail = f"{type(exc).__name__}: {exc}"
                raise failure(name, command=command, detail=detail) from exc

        return wrapper

    return decorate
