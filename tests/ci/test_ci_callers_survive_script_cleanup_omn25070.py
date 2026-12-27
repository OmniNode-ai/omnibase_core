# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""OMN-25070 AC6: CI never depends on an omnibase_core console script T1 removes.

T1 of the customer delivery plan takes the check tools out of the customer install, so the
console scripts omnibase_core declares (all but the customer launchers ``onex`` and
``omni-agent``) can disappear from the published package. Every caller must survive that:

* a workflow or composite action ``run:`` step that executes one of those scripts, directly,
  through ``uv run`` or from ``.venv/bin``, fails once the script is gone;
* a hook ``entry:`` in ``.pre-commit-hooks.yaml`` that names one breaks every repository that
  uses omnibase_core's hooks, and a local hook ``entry:`` breaks this repository;
* the reusable ``validate-docs.yml`` standalone mode installed omnibase_core as a uv tool and
  ran its script, which yields no command once the package declares none.

Callers run ``python -m <module>`` instead. The last case checks that every such module
exists in this checkout and runs as a module, so a misspelt replacement fails here rather
than in a downstream CI run.

The other registry repositories (``src/omnibase_core/contracts/repo_layers.yaml``) are
scanned with the same rule when they are checked out beside this one, as in an
``${OMNI_HOME}/<repo>`` workspace; a CI job holding only this checkout scans this repository.
"""

from __future__ import annotations

import importlib.util
import re
import shlex
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CUSTOMER_LAUNCHERS = frozenset({"onex", "omni-agent"})


def _removable_scripts() -> frozenset[str]:
    scripts = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["scripts"]
    return frozenset(name for name in scripts if name not in CUSTOMER_LAUNCHERS)


def _registry_roots() -> list[Path]:
    """This checkout, then every registry repository checked out beside it."""
    layers = yaml.safe_load(
        (REPO_ROOT / "src/omnibase_core/contracts/repo_layers.yaml").read_text(
            encoding="utf-8"
        )
    )
    siblings = [REPO_ROOT.parent / entry["repo"] for entry in layers["repos"]]
    return [REPO_ROOT] + [
        path
        for path in siblings
        if path.name != "omnibase_core" and (path / ".git").exists()
    ]


def _shell_texts(root: Path) -> list[tuple[str, str]]:
    """(location, shell text) for every workflow/action run step and hook entry."""
    return [text for group in _shell_text_groups(root) for text in group]


def _shell_text_groups(root: Path) -> list[list[tuple[str, str]]]:
    """The same texts, grouped: one group per workflow job or composite action, in step
    order, and one per hook entry or script."""
    groups: list[list[tuple[str, str]]] = []
    github = root / ".github"
    for path in sorted(github.rglob("*.y*ml")) if github.is_dir() else []:
        if "workflows" not in path.parts and "actions" not in path.parts:
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        jobs = list((doc.get("jobs") or {}).values()) if isinstance(doc, dict) else []
        runs = (doc.get("runs") or {}) if isinstance(doc, dict) else {}
        step_lists = [job.get("steps") or [] for job in jobs if isinstance(job, dict)]
        step_lists.append(runs.get("steps") or [] if isinstance(runs, dict) else [])
        for steps in step_lists:
            group: list[tuple[str, str]] = []
            for step in steps:
                if isinstance(step, dict) and isinstance(step.get("run"), str):
                    name = step.get("name") or step.get("id") or "?"
                    group.append(
                        (f"{path.relative_to(root)} step {name!r}", step["run"])
                    )
            if group:
                groups.append(group)
    for config in (".pre-commit-hooks.yaml", ".pre-commit-config.yaml"):
        path = root / config
        if not path.is_file():
            continue
        loaded: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        if config == ".pre-commit-hooks.yaml":
            hooks = loaded or []
        else:  # only local hooks run an entry from this checkout's environment
            hooks = [
                hook
                for block in (loaded or {}).get("repos", [])
                if block.get("repo") == "local"
                for hook in block.get("hooks", [])
            ]
        for hook in hooks:
            if isinstance(hook.get("entry"), str):
                groups.append([(f"{config} hook {hook['id']!r}", hook["entry"])])
    # Shell scripts are callers too: a step or a person runs them by path.
    scripts = root / "scripts"
    for path in sorted(scripts.rglob("*.sh")) if scripts.is_dir() else []:
        groups.append([(str(path.relative_to(root)), path.read_text(encoding="utf-8"))])
    return groups


def _invocations(text: str, scripts: frozenset[str]) -> list[str]:
    """Script names ``text`` executes as a command.

    A dashed script name standing as a whole word, or as the last part of a ``bin/`` path
    (``.venv/bin/<script>``), is an invocation, except where it is a pre-commit hook id
    handed to ``pre-commit run`` or listed in ``SKIP``: a hook id that shares the script's
    name runs the hook's own entry, which this test checks separately.
    """
    found = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or re.search(
            r"pre-commit\S*\s+run\b|\bSKIP=", stripped
        ):
            continue
        for name in scripts:
            word = rf"(?:(?<=bin/)|(?<![\w./-])){re.escape(name)}(?![\w-])"
            if re.search(word, stripped):
                found.append(name)
    return found


def _hook_ids(root: Path) -> frozenset[str]:
    path = root / ".pre-commit-config.yaml"
    if not path.is_file():
        return frozenset()
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return frozenset(
        hook["id"] for block in doc.get("repos", []) for hook in block.get("hooks", [])
    )


def _own_scripts(root: Path) -> frozenset[str]:
    """Console scripts the scanned repository declares itself.

    A repository that declares a script of the same name runs its own program, which T1
    does not remove (onex_change_control declares its own check-imperative-contracts).
    """
    if root == REPO_ROOT:
        return frozenset()
    path = root / "pyproject.toml"
    if not path.is_file():
        return frozenset()
    project = tomllib.loads(path.read_text(encoding="utf-8")).get("project", {})
    return frozenset(project.get("scripts", {}))


def _offenders(root: Path) -> list[str]:
    removable = _removable_scripts()
    own = _own_scripts(root)
    hook_ids = _hook_ids(root)
    offenders = []
    for location, text in _shell_texts(root):
        # A repository's own script of the same name is exempt only where the step does not
        # fetch omnibase_core itself (`uvx --from omnibase_core`, `uv tool install omnibase_core`):
        # there the name runs core's copy, which T1 removes.
        fetches_core = bool(re.search(r"omnibase[_-]core", text))
        scripts = removable if fetches_core else removable - own
        # A step that drives pre-commit (`pre-commit run "$hook"` over a list of names) names
        # hook ids, which run the hook's entry; the entries are checked on their own.
        runs_precommit = bool(re.search(r"pre-commit\S*\s+run\b", text))
        offenders += [
            f"{location}: {name}"
            for name in _invocations(text, scripts)
            if not (runs_precommit and name in hook_ids)
        ]
    return offenders


# The customer launchers move out of omnibase_core (OMN-25070 AC3, the launcher move):
# only omninode-onex will declare them. A CI step or hook that runs `onex` as a command
# stops working then, so every caller runs the CLI module instead:
# `python -m omnibase_core.cli.cli_commands <args>`. "onex" is also an ordinary word in
# step names, messages and paths, so only a command position counts: the start of a
# line or of a pipeline element, after exec/then/do/time/if/!/env, as the program of
# `uv run [flags]` or `uvx [flags]`, or as a `.../bin/onex` or `$VAR/onex` path.
_LAUNCHER_PREFIX = (
    # a command group's { needs whitespace after it; ${VAR} is not one
    r"(?:^|[;&|(]\s*|\{\s+|\$\(\s*"
    # wrappers that run their arguments as a command
    # a negating ! stands alone as a word (\b cannot sit before it)
    r"|(?<!\S)!\s+"
    r"|\b(?:exec(?:\s+-a\s+\S+)?|then|do|time|if|nohup|command|xargs(?:\s+-\S+)*"
    r"|timeout(?:\s+-\S+)*\s+\S+|stdbuf(?:\s+-\S+)+|sudo(?:\s+-\w+(?:\s+(?!onex\b|omni-agent\b)[^\s-]\S*)?)*"
    r"|(?:uv\s+tool|pipx|poetry|hatch)\s+run(?:\s+--?[\w-]+(?:[= ](?!onex\b|omni-agent\b)[^\s-]\S*)?)*(?:\s+--)?)\s+"
    r"|\benv(?:\s+-\S+)*(?:\s+\w+=\S+)*\s+"
    # leading VAR=value assignments
    r"|^(?:\w+=[^\s(]*\s+)+"
    # a wrapper script that runs its arguments, e.g. scripts/uv-run-worktree-safe.sh
    r"|\S+\.sh\s+"
    r"|\buv\s+run(?:\s+--?[\w-]+(?:[= ](?!onex\b|omni-agent\b)[^\s-]\S*)?)*(?:\s+--)?\s+"
    # a runner held in a variable, e.g. ${UV} run
    r"|\$\{?\w+\}?\s+run(?:\s+--?[\w-]+(?:[= ](?!onex\b|omni-agent\b)[^\s-]\S*)?)*(?:\s+--)?\s+"
    r"|\buvx(?:\s+--?[\w-]+(?:[= ](?!onex\b|omni-agent\b)[^\s-]\S*)?)*\s+)"
)
_LAUNCHER_CALL = re.compile(
    _LAUNCHER_PREFIX
    + r"[\"']?(?:[\w$.{}~/-]*bin/|\$\{?\w+\}?/)?(onex|omni-agent)[\"']?(?=[\s;&|)>]|$)"
)


# A command string handed to a shell runs its contents (-c alone or among combined
# flags, as in -lc or -euxc).
_SHELL_C = re.compile(r"\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c\s+(['\"])(.*?)\1")
# A $( ) substitution runs its contents.
_DOLLAR_PAREN = re.compile(r"\$\(([^()]*)\)")
# A backtick substitution runs its contents; an escaped backtick is a literal character.
_BACKTICK = re.compile(r"(?<!\\)`([^`]*?)(?<!\\)`")
# The arguments of echo or printf, each a quoted string or a bare word, up to the next
# command separator; the quoted ones are a printed message, not a command.
_PRINTED = re.compile(
    r"\b(echo|printf)((?:\s+(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|[^\s;&|)'\"]+))*)"
)
_QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
_SINGLE_QUOTED = re.compile(r"'[^']*'")
# Not counted: `docker run|exec <image> onex ...` runs the onex of a container image,
# which is that image's own install, not a launcher this checkout's CI resolves.


def _strip_comment(line: str) -> str:
    """``line`` without a trailing comment; a ``#`` inside quotes is not one."""
    in_single = False
    in_double = False
    for i, ch in enumerate(line):
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if in_double:
            if ch == '"' and (i == 0 or line[i - 1] != "\\"):
                in_double = False
            continue
        if ch in ("'", '"'):
            if i == 0 or line[i - 1] != "\\":
                if ch == "'":
                    in_single = True
                else:
                    in_double = True
            continue
        if ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line


def _command_texts(text: str) -> list[str]:
    """``text`` and, recursively, every shell string and substitution it runs."""
    texts = [text]
    for match in _SHELL_C.finditer(text):
        texts.extend(_command_texts(match.group(2)))
    # Inside single quotes a substitution is literal text, so it runs nothing.
    unquoted = _SINGLE_QUOTED.sub("''", text)
    for pattern in (_DOLLAR_PAREN, _BACKTICK):
        for match in pattern.finditer(unquoted):
            texts.extend(_command_texts(match.group(1)))
    return texts


def _launcher_calls(text: str) -> list[str]:
    """Lines of ``text`` that run ``onex`` or ``omni-agent`` as a command."""
    found = []
    # A command continued with a trailing backslash is one logical line.
    for line in re.sub(r"\\\n\s*", " ", text).splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        command = _strip_comment(stripped)
        # What the line runs inside strings and substitutions is read before the
        # printed messages are blanked, so `echo "$(onex --version)"` still counts.
        inner = _command_texts(command)[1:]
        outer = _PRINTED.sub(
            lambda m: m.group(1) + _QUOTED.sub("''", m.group(2)), command
        )
        if any(_LAUNCHER_CALL.search(part) for part in [outer, *inner]):
            found.append(stripped)
    return found


# A line installs the customer package omninode-onex, which owns the onex launcher
# (OMN-25070 AC2, AC3), when one of its shell commands is pip, uv pip, uv tool, pipx (or a
# shell function whose name ends in pipx, as the customer-machine probes wrap it) or
# python -m pip, running `install` without --dry-run, with omninode-onex (optionally with
# extras or a version) as a package argument. Text that only mentions the name (an echo,
# a -r, -c or -e value, a path, another command after ; && || |) installs nothing.
_OWNER_PACKAGE = re.compile(
    r"omninode-onex(?:\[[\w,-]+\])?(?:(?:==|>=|<=|~=|!=|>|<)\S+)?"
)
_VALUE_OPTIONS = frozenset(
    {"-r", "--requirement", "-c", "--constraint", "-e", "--editable"}
)
_ASSIGNMENT = re.compile(r"\w+=\S*")
_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?")


def _install_arguments(command: list[str]) -> list[str] | None:
    """The arguments after `install` when ``command`` is a package install, else None."""
    while command and (command[0] == "sudo" or _ASSIGNMENT.fullmatch(command[0])):
        command = command[1:]
    if len(command) >= 2 and command[0].split("/")[-1] in {"pip", "pip3"}:
        rest = command[1:]
    elif len(command) >= 3 and command[0] == "uv" and command[1] in {"pip", "tool"}:
        rest = command[2:]
    elif len(command) >= 2 and command[0].endswith("pipx"):
        rest = command[1:]
    elif (
        len(command) >= 4
        and _PYTHON.fullmatch(command[0].split("/")[-1])
        and command[1:3] == ["-m", "pip"]
    ):
        rest = command[3:]
    else:
        return None
    return rest[1:] if rest and rest[0] == "install" else None


def _shell_commands(line: str) -> list[list[str]]:
    """The words of each shell command on ``line``."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes: read as running nothing
        return []
    commands: list[list[str]] = [[]]
    for token in tokens:
        if token in {";", "&&", "||", "|", "&"}:
            commands.append([])
        else:
            commands[-1].append(token)
    return commands


def _owner_wheel_folders(line: str) -> set[str]:
    """The --out-dir of each `uv build` on ``line`` that builds the omninode-onex wheel
    from its source folder."""
    folders: set[str] = set()
    for command in _shell_commands(line):
        if command[:2] != ["uv", "build"] or "--sdist" in command:
            continue
        for flag, folder, source in zip(
            command[2:], command[3:], command[4:], strict=False
        ):
            if flag == "--out-dir" and source.split("/")[-1] == "omninode-onex":
                folders.add(folder)
    return folders


def _is_owner_wheel(argument: str, folders: set[str]) -> bool:
    """Whether ``argument`` names the omninode-onex wheel built into one of ``folders``."""
    folder, _, name = argument.rpartition("/")
    return folder in folders and (
        name == "*.whl" or (name.startswith("omninode_onex-") and name.endswith(".whl"))
    )


def _installs_owner(line: str, wheel_folders: set[str] | None = None) -> bool:
    """Whether a command on ``line`` installs omninode-onex (see _OWNER_PACKAGE), by name
    or as the wheel its job built into one of ``wheel_folders``."""
    for command in _shell_commands(line):
        arguments = _install_arguments(command)
        if arguments is None or "--dry-run" in arguments:
            continue
        skip = False
        for argument in arguments:
            if skip:
                skip = False
                continue
            if argument in _VALUE_OPTIONS:
                skip = True
                continue
            if argument.startswith("-"):
                continue
            if _OWNER_PACKAGE.fullmatch(argument) or _is_owner_wheel(
                argument, wheel_folders or set()
            ):
                return True
    return False


# `onex() { <python> -m omnibase_core.cli.cli_commands "$@"; }` at the top level of a
# step: a later plain `onex` in that step runs the module, not the launcher. A definition
# indented under an `if` may not have run, so it does not count. After an unset, or a
# heredoc or a quote left open that may feed another shell, it is no longer relied on.
_MODULE_FUNCTION = re.compile(
    r"onex\s*\(\)\s*\{\s+[\"']?(?:[\w$.{}~/-]*python[\d.]*|\$\{?\w+\}?)[\"']?"
    r"\s+-m\s+omnibase_core\.cli\.cli_commands\s+\"\$@\";\s*\}\s*"
)
# A plain `onex` where the shell looks functions up. A path, `uv run`, `command`,
# `timeout` and other programs never see a function, so those forms still count.
_FUNCTION_CALL = re.compile(
    r"(^|[;&|(]\s*|(?<!\S)!\s+|\b(?:then|do|time|if)\s+)onex(?=[\s;&|)>]|$)"
)


def _function_lost(line: str) -> bool:
    return bool(re.search(r"<<|\bunset\b", line)) or any(
        line.count(quote) % 2 for quote in "'\""
    )


def _without_function_calls(line: str) -> str:
    """``line`` with calls of a step's own onex function blanked. Quoted text is handed
    to another program (`bash -c`, `ssh`, `su -c`), which does not have the function, so
    a line that quotes onex is left as it is, unless each one starts a $( ) in double
    quotes, which this shell runs."""
    for quoted in _QUOTED.findall(line):
        run_here = r"\$\(\s*onex\b" if quoted[0] == '"' else r"(?!)"
        if "onex" in re.sub(run_here, "", quoted):
            return line
    return _FUNCTION_CALL.sub(r"\1:", line)


def _launcher_callers(root: Path) -> list[str]:
    """Launcher calls not preceded, in their own job or action, by an install of
    omninode-onex. A job that installs the launcher's owner first, from the index or as a
    wheel it built itself, depends on no script omnibase-core removed; neither does a step
    whose own onex function runs the module. A hook entry or a script always counts."""
    callers: list[str] = []
    for group in _shell_text_groups(root):
        owner_installed = False
        wheel_folders: set[str] = set()
        for location, text in group:
            own_function = False  # each step is a shell of its own
            for line in re.sub(r"\\\n\s*", " ", text).splitlines():
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                command = _strip_comment(stripped)
                own_function = own_function and not _function_lost(command)
                read = _without_function_calls(stripped) if own_function else stripped
                if not owner_installed and _launcher_calls(read):
                    callers.append(f"{location}: {stripped}")
                if _installs_owner(command, wheel_folders):
                    owner_installed = True
                wheel_folders |= _owner_wheel_folders(command)
                if _MODULE_FUNCTION.fullmatch(line):
                    own_function = True
    return callers


def test_a_repository_running_its_own_script_of_that_name_is_not_a_caller(
    tmp_path: Path,
) -> None:
    core_script = sorted(_removable_scripts())[0]

    def repository(name: str, declares_it: bool, run: str = "uv run") -> Path:
        root = tmp_path / name
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / ".github" / "workflows" / "ci.yml").write_text(
            "jobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n"
            f"      - run: {run} {core_script} --verbose\n",
            encoding="utf-8",
        )
        scripts = f'[project.scripts]\n{core_script} = "own.module:main"\n'
        (root / "pyproject.toml").write_text(
            '[project]\nname = "x"\n' + (scripts if declares_it else ""),
            encoding="utf-8",
        )
        return root

    assert _offenders(repository("declares", declares_it=True)) == []
    assert _offenders(repository("borrows", declares_it=False)) != []
    # Declaring the name does not exempt a step that runs omnibase_core's own copy.
    assert (
        _offenders(
            repository(
                "declares_but_fetches_core",
                declares_it=True,
                run="uvx --from omnibase_core",
            )
        )
        != []
    )


@pytest.mark.parametrize("root", _registry_roots(), ids=lambda p: p.name)
def test_no_ci_caller_runs_a_removable_console_script(root: Path) -> None:
    offenders = _offenders(root)
    assert offenders == [], (
        "these CI callers run an omnibase_core console script that OMN-25070 (T1) removes "
        "from the customer install; run `python -m <module>` instead:\n  "
        + "\n  ".join(sorted(set(offenders)))
    )


def test_standalone_validate_docs_needs_no_installed_script() -> None:
    workflow = (REPO_ROOT / ".github/workflows/validate-docs.yml").read_text(
        encoding="utf-8"
    )
    assert "uv tool install omnibase_core" not in workflow, (
        "standalone mode must not rely on a console script from a uv tool install of "
        "omnibase_core; run the module with `uv run --no-project --with omnibase_core`"
    )
    assert "--with omnibase_core python -m" in workflow


def test_every_python_dash_m_target_runs_as_a_module() -> None:
    targets = set()
    for _, text in _shell_texts(REPO_ROOT):
        targets.update(re.findall(r"python3?\s+-m\s+(omnibase_core[\w.]*)", text))
    assert targets, "no python -m caller found; the scan itself is broken"
    broken = []
    for module in sorted(targets):
        spec = importlib.util.find_spec(module)
        if spec is None or spec.origin is None:
            broken.append(f"{module}: not importable")
            continue
        source = Path(spec.origin).read_text(encoding="utf-8")
        is_package_main = Path(spec.origin).name == "__main__.py"
        if not is_package_main and not re.search(
            r"^if __name__ == [\"']__main__[\"']:", source, re.M
        ):
            if spec.submodule_search_locations and importlib.util.find_spec(
                f"{module}.__main__"
            ):
                continue
            broken.append(f"{module}: no `if __name__ == '__main__'` block")
    assert broken == [], "python -m targets that cannot run:\n  " + "\n  ".join(broken)


@pytest.mark.parametrize(
    "line",
    [
        "uv run onex node node_x",
        "uv run --frozen onex spdx validate",
        "if uv run onex compliance check --help >/dev/null 2>&1; then",
        "onex node node_release_notes_apply_effect \\",
        '"$bin_dir/onex" --version',
        "out=$(onex --version)",
        "uvx --from omnibase-core onex --help",
        "env A=1 OMNIBASE_PATH=/app onex ledger query --stdin",
        "bash scripts/uv-run-worktree-safe.sh onex spdx validate",
        "timeout 60 onex node x",
        "sudo -u runner onex node x",
        "xargs onex node",
        "nohup onex node x &",
        "FOO=1 onex node x",
        "uv tool run onex --help",
        "pipx run onex --help",
        "uv run -- onex --help",
        "uv tool run --from omninode-onex onex --help",
        "test -x x && onex;",
        "out=$(onex)",
        "uv run \\\n  onex node x",
        # a command string handed to a shell, a backtick substitution, a variable runner
        "bash -c 'onex node x'",
        'sh -c "onex --help"',
        "out=`onex --version`",
        "${UV} run onex x",
        "$UV run onex --help",
        # a substitution inside a printed message still runs
        'echo "v: $(uv run onex --version)"',
        'echo "`onex v`"',
        # a # inside quotes is not a comment; combined shell flags still take -c
        'echo "step # 1" && onex x',
        "bash -lc 'onex x'",
        "bash -euxc 'onex x'",
        # a command group or function body
        "run() { onex node x; }",
        # a negated command
        "if ! onex node x; then",
        "! onex x",
    ],
)
def test_a_launcher_command_is_recognised(line: str) -> None:
    assert len(_launcher_calls(line)) == 1, line


@pytest.mark.parametrize(
    "line",
    [
        "name: onex architecture",
        'echo "no onex for the customer"',
        "path plugins/onex/skills",
        "plugins/onex \\",
        "ONEX_STATE=.onex_state",
        # .github/workflows/ci.yml: escaped backticks print literally
        'echo "- declares a node dispatch (\\`onex run-node\\` / \\`onex node\\` /"',
        "uv run python -m omnibase_core.cli.cli_commands compliance check",
        "command -v onex >/dev/null",
        "bash scripts/check.sh plugins/onex",
        'PLUGIN_JSON=$(find "$TMPDIR/onex" -name plugin.json)',
        # words that start a command elsewhere, inside a printed message or a comment
        'echo "if onex is missing, skip"',
        'echo "then onex runs the node"',
        'echo "ok; onex is installed"',
        'echo "do onex node"',
        'echo "time onex took 3s"',
        'echo "(onex)"',
        'echo "a | onex b"',
        "x=1 # then onex x",
        'printf "then onex %s\\n" x',
        # an escaped backtick inside quotes is a literal character, not a substitution
        'say "  Until this is converged, an \\`onex delegate\\` through the plugin"',
        "${SCRIPT_NAME} — Trigger the ONEX build loop via \\`onex run\\`",
        # every quoted argument of a printed message is prose, not only the first
        'echo "a" "then onex b"',
        "echo 'a' 'b; onex c'",
        "printf '%s\\n' \"then onex\"",
        # inside single quotes a substitution is literal text
        "echo '$(onex)'",
        # omniweb m3-customer-pass-chain.yml: a ${VAR} brace is not a command group
        'bin="${RUNNER_TEMP}/onex-venv/bin/onex"',
    ],
)
def test_prose_and_the_module_form_are_not_launcher_calls(line: str) -> None:
    assert _launcher_calls(line) == []


def test_a_launcher_script_under_scripts_is_scanned(tmp_path: Path) -> None:
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "roll.sh").write_text("uv run onex spdx fix src\n", encoding="utf-8")
    assert any(
        "scripts/roll.sh" in location and _launcher_calls(text)
        for location, text in _shell_texts(tmp_path)
    )


@pytest.mark.parametrize("root", _registry_roots(), ids=lambda p: p.name)
def test_no_ci_caller_runs_the_onex_launcher(root: Path) -> None:
    callers = _launcher_callers(root)
    assert callers == [], (
        "these CI callers run the onex launcher, which only omninode-onex declares "
        "(OMN-25070), without installing omninode-onex first in their job; install it "
        "first or run `python -m omnibase_core.cli.cli_commands <args>` instead:\n  "
        + "\n  ".join(sorted(set(callers)))
    )


def _workflow(root: Path, jobs: str) -> Path:
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "probe.yml").write_text(
        "jobs:\n" + jobs, encoding="utf-8"
    )
    return root


def test_a_job_that_installs_omninode_onex_first_may_run_its_launcher(
    tmp_path: Path,
) -> None:
    # The customer package owns the onex launcher (OMN-25070 AC2, AC3), so a job that
    # installs it before calling onex depends on no script omnibase-core removed: the
    # customer-machine probes of omninode_infra (c14, c30, c31) do exactly this.
    across_steps = _workflow(
        tmp_path / "across",
        "  probe:\n    steps:\n"
        '      - run: uv pip install --quiet --python "${venv}/bin/python" omninode-onex\n'
        "      - run: '\"${venv}/bin/onex\" --version'\n",
    )
    one_step = _workflow(
        tmp_path / "one",
        "  probe:\n    steps:\n"
        "      - run: |\n"
        "          customer_pipx install --python /usr/bin/python3 omninode-onex\n"
        '          "${home}/.local/bin/onex" delegate --help\n',
    )
    assert _launcher_callers(across_steps) == []
    assert _launcher_callers(one_step) == []


def test_a_launcher_call_without_the_owner_installed_first_in_its_job_is_a_caller(
    tmp_path: Path,
) -> None:
    never = _workflow(
        tmp_path / "never",
        "  probe:\n    steps:\n"
        '      - run: uv pip install --python "${venv}/bin/python" omnibase-core\n'
        "      - run: '\"${venv}/bin/onex\" --version'\n",
    )
    too_late = _workflow(
        tmp_path / "late",
        "  probe:\n    steps:\n"
        "      - run: |\n"
        '          "${venv}/bin/onex" --version\n'
        '          uv pip install --python "${venv}/bin/python" omninode-onex\n',
    )
    other_job = _workflow(
        tmp_path / "other",
        "  setup:\n    steps:\n"
        '      - run: uv pip install --python "${venv}/bin/python" omninode-onex\n'
        "  probe:\n    steps:\n"
        "      - run: '\"${venv}/bin/onex\" --version'\n",
    )
    for root in (never, too_late, other_job):
        assert len(_launcher_callers(root)) == 1, root.name


@pytest.mark.parametrize(
    "line",
    [
        'uv pip install --quiet --python "${venv}/bin/python" omninode-onex',
        "customer_pipx install --python /usr/bin/python3 omninode-onex || exit 4",
        "pipx install omninode-onex==0.0.6",
        "sudo pip install omninode-onex",
        '"${venv}/bin/python" -m pip install "omninode-onex>=0.0.6"',
        "uv tool install --python 3.12 omninode-onex[dev]",
    ],
)
def test_a_real_install_of_omninode_onex_counts_as_owner_installed_first(
    line: str,
) -> None:
    assert _installs_owner(line)


@pytest.mark.parametrize(
    "line",
    [
        'echo "pip install omninode-onex"',
        "pip install -r omninode-onex",
        "pip install omnibase-core --constraint omninode-onex",
        "pip install omnibase-core && echo omninode-onex",
        "pip install omnibase-core; pip uninstall -y omninode-onex",
        "pip install --dry-run omninode-onex",
        "uv pip install -e packages/omninode-onex",
        "pip uninstall omninode-onex",
        "pip download omninode-onex",
        "pip install omninode-onex-extra",
        "echo -m pip install omninode-onex",
        "grep -m pip install omninode-onex",
    ],
)
def test_a_line_that_does_not_install_omninode_onex_is_not_owner_installed_first(
    line: str,
) -> None:
    assert not _installs_owner(line)


_BUILD = 'uv build --out-dir "$RUNNER_TEMP/dist" candidate/packages/omninode-onex'
_INSTALL_BUILT = (
    'VIRTUAL_ENV="$RUNNER_TEMP/onex" uv pip install "$RUNNER_TEMP"/dist/*.whl'
)
_CALL = 'got="$("$RUNNER_TEMP/onex/bin/onex" --version)"'


def _one_step(root: Path, *lines: str) -> Path:
    body = "".join(f"          {line}\n" for line in lines)
    return _workflow(root, "  probe:\n    steps:\n      - run: |\n" + body)


def test_a_job_that_builds_and_installs_the_owner_wheel_may_run_its_launcher(
    tmp_path: Path,
) -> None:
    # omnimarket release-check.yml: the release candidate is built from its source folder
    # and its wheel installed, so the job runs the launcher that wheel declares.
    root = _one_step(tmp_path, _BUILD, _INSTALL_BUILT, _CALL)
    assert _launcher_callers(root) == []


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([_INSTALL_BUILT, _CALL], id="a wheel nobody built here"),
        pytest.param([_BUILD, _CALL], id="built but never installed"),
        pytest.param([_INSTALL_BUILT, _BUILD, _CALL], id="installed before the build"),
        pytest.param(
            [_BUILD.replace("omninode-onex", "omnibase-core"), _INSTALL_BUILT, _CALL],
            id="another package built",
        ),
        pytest.param(
            [_BUILD, _INSTALL_BUILT.replace("/dist/", "/other/"), _CALL],
            id="a wheel from another folder",
        ),
        pytest.param(
            [_BUILD, _INSTALL_BUILT.replace("*.whl", "omnibase_core-1.whl"), _CALL],
            id="another wheel from that folder",
        ),
        pytest.param(
            [_BUILD, _INSTALL_BUILT.replace("install", "install --dry-run"), _CALL],
            id="a dry run",
        ),
        pytest.param(
            [_BUILD.replace("uv build", "uv build --sdist"), _INSTALL_BUILT, _CALL],
            id="no wheel built",
        ),
        pytest.param([f"echo '{_BUILD}'", _INSTALL_BUILT, _CALL], id="a printed build"),
    ],
)
def test_a_job_without_its_own_owner_wheel_installed_is_still_a_caller(
    tmp_path: Path, lines: list[str]
) -> None:
    assert len(_launcher_callers(_one_step(tmp_path, *lines))) == 1


_FUNCTION = 'onex() { "${ONEX_PY}" -m omnibase_core.cli.cli_commands "$@"; }'


@pytest.mark.parametrize(
    "call",
    [
        'if ! onex settings list --help >/dev/null 2>"${said}"; then',
        'rows="$(onex settings list --overlay x 2>"${said}")" || status=$?',
        "onex doctor",
        "true && onex doctor",
    ],
)
def test_a_step_whose_onex_function_runs_the_module_is_not_a_caller(
    tmp_path: Path, call: str
) -> None:
    # omninode_infra own-model-customer-local-answer.yml names its module call `onex`.
    assert _launcher_callers(_one_step(tmp_path, _FUNCTION, call)) == []


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param(["onex doctor", _FUNCTION], id="called before it is defined"),
        pytest.param([_FUNCTION, "uv run onex doctor"], id="uv run skips functions"),
        pytest.param([_FUNCTION, '"$bin/onex" doctor'], id="a path skips functions"),
        pytest.param([_FUNCTION, "command onex doctor"], id="command skips functions"),
        pytest.param([_FUNCTION, "timeout 5 onex doctor"], id="timeout runs a program"),
        pytest.param(
            [_FUNCTION, "bash -c 'true; onex doctor'"], id="a child shell has none"
        ),
        pytest.param(
            [_FUNCTION, "ssh lab 'cd /srv && onex doctor'"], id="another host has none"
        ),
        pytest.param(
            [_FUNCTION, "ssh lab 'v=$(onex doctor)'"], id="another host substitutes it"
        ),
        pytest.param(
            [_FUNCTION, 'su runner -c "true; onex doctor"'], id="another user has none"
        ),
        pytest.param(
            [_FUNCTION, "bash <<'EOF'", "onex doctor", "EOF"],
            id="a shell fed a heredoc",
        ),
        pytest.param(
            [_FUNCTION, "unset -f onex", "onex doctor"], id="the function removed"
        ),
        pytest.param(
            [_FUNCTION, 'bash -c "cd $(pwd) && onex doctor"'],
            id="a child shell beside a substitution",
        ),
        pytest.param(
            [_FUNCTION, "ssh lab '", "onex doctor", "'"], id="quoted over several lines"
        ),
        pytest.param(
            [_FUNCTION, "unset -f onex; onex doctor"], id="removed on the same line"
        ),
        pytest.param([_FUNCTION, "omni-agent run"], id="the other launcher"),
        pytest.param(
            ['onex() { command onex "$@"; }', "onex doctor"],
            id="a function around the launcher",
        ),
        pytest.param(
            ['if [ -n "$X" ]; then', f"  {_FUNCTION}", "fi", "onex doctor"],
            id="a function defined only sometimes",
        ),
    ],
)
def test_a_launcher_call_an_onex_function_does_not_cover_is_still_a_caller(
    tmp_path: Path, lines: list[str]
) -> None:
    # The plain call itself is flagged, not only a definition that names the launcher.
    call = next(line for line in lines if re.search(r"(onex|omni-agent)\"? \w+", line))
    callers = _launcher_callers(_one_step(tmp_path, *lines))
    assert any(caller.endswith(call) for caller in callers), callers


def test_an_onex_function_does_not_reach_the_next_step(tmp_path: Path) -> None:
    root = _workflow(
        tmp_path,
        "  probe:\n    steps:\n"
        f"      - run: |\n          {_FUNCTION}\n          onex doctor\n"
        "      - run: onex doctor\n",
    )
    assert len(_launcher_callers(root)) == 1
