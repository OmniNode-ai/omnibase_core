# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""CLI commands for omnibase_core."""

from __future__ import annotations

import importlib
import json as _json
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

import click

import omnibase_core.models.cli.model_cli_command_surface as _surface
from omnibase_core.enums.enum_cli_exit_code import EnumCLIExitCode
from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
from omnibase_core.enums.enum_log_level import EnumLogLevel
from omnibase_core.errors.exception_groups import PYDANTIC_MODEL_ERRORS
from omnibase_core.errors.model_onex_error import ModelOnexError

if TYPE_CHECKING:
    from omnibase_core.validation.validator_utils import ModelValidationResult

# Display configuration constants
MAX_ERRORS_DISPLAYED = 5  # Maximum errors shown before truncation in validation output


def get_version(
    distributions: tuple[str, ...] = ("omninode-onex", "omnibase_core"),
) -> str:
    """The version `onex --version` prints; never raises, so --version always works.

    Order: the first installed of `distributions` (by default the customer package
    omninode-onex, then omnibase_core), then omnibase_core.__version__, then "unknown".
    """
    try:
        from importlib.metadata import PackageNotFoundError, version

        # OMN-25070: a customer installs omninode-onex, so that is the version they see.
        for distribution in distributions:
            try:
                return version(distribution)
            except PackageNotFoundError:
                continue
        raise PackageNotFoundError("omnibase_core")
    except (ImportError, PackageNotFoundError):
        # Fallback to __init__.py version
        try:  # fallback-ok: version getter must never crash
            from omnibase_core import __version__

            return __version__
        except (ImportError, AttributeError):
            return "unknown"


def print_version(
    ctx: click.Context,
    _param: click.Parameter,
    value: bool,
) -> None:
    """Print version and exit.

    Args:
        ctx: Click context.
        _param: Click parameter (unused).
        value: Whether the flag was provided.
    """
    if not value or ctx.resilient_parsing:
        return
    click.echo(f"onex version {get_version()}")
    ctx.exit(0)


# --------------------------------------------------------------------------
# Lazy built-in command loading (OMN-19444)
# --------------------------------------------------------------------------
#
# Every built-in core command used to be imported at module level: ``from
# omnibase_core.cli.cli_doctor import doctor`` followed immediately by
# ``cli.add_command(doctor)``, repeated ~20 times. That meant importing this
# module at all -- for ANY onex invocation, from ``onex doctor --help`` to a
# bare ``onex --help`` -- paid for every command's own transitive import
# tree whether or not that command was ever invoked (measured: 5.1-6.1s on a
# clean install, most of it commands nobody asked for). ``_LazyCoreCommandGroup``
# defers each built-in's import to the first time click actually resolves that
# command by name, so ``onex <cmd> ...`` only pays for ``<cmd>``'s own
# dependency tree.
#
# The onex.cli EXTENSION group (kafka, delegate, market, cloud, ... contributed
# by other distributions) loads lazily too, through
# ``register_lazy_cli_extensions`` below: eagerly loading every advertised
# extension cost ~3s of ``onex delegate --help`` on a co-installed
# omnibase_infra, because importing this module imported auth, kafka, skill
# and the rest before click had resolved ``delegate``. The OMN-16967 fail-loud
# contract is kept in the shapes that do not need a load: name collisions
# still raise at import. A malformed extension still raises, never skips, when
# click resolves it by name or when the root listing renders every command.
_LAZY_BUILTIN_COMMANDS: dict[str, tuple[str, str]] = {
    "compliance": ("omnibase_core.cli.cli_compliance", "compliance_group"),
    "composition-report": (
        "omnibase_core.cli.cli_composition_report",
        "composition_report",
    ),
    "contract": ("omnibase_core.cli.cli_contract", "contract"),
    "demo": ("omnibase_core.cli.cli_demo", "demo"),
    "db": ("omnibase_core.cli.cli_db_migration", "db"),
    "spdx": ("omnibase_core.cli.cli_spdx", "spdx"),
    "validate-shape": ("omnibase_core.cli.cli_validate_shape", "validate_shape"),
    "new": ("omnibase_core.cli.cli_new", "new_group"),
    "init": ("omnibase_core.cli.cli_init", "init_command"),
    "registry": ("omnibase_core.cli.cli_registry", "registry"),
    "doctor": ("omnibase_core.cli.cli_doctor", "doctor"),
    "install": ("omnibase_core.cli.cli_install", "cli_install"),
    "uninstall-package": ("omnibase_core.cli.cli_install", "cli_uninstall"),
    "scaffold-channel-adapter": (
        "omnibase_core.cli.cli_scaffold_channel",
        "cli_scaffold_channel_adapter",
    ),
    "port-openclaw": ("omnibase_core.cli.cli_port_openclaw", "cli_port_openclaw"),
    "run": ("omnibase_core.cli.cli_run", "run"),
    "run-node": ("omnibase_core.cli.cli_run_node", "run_node"),
    "pack": ("omnibase_core.cli.cli_pack", "cli_pack"),
    "bootstrap": ("omnibase_core.cli.cli_bootstrap", "bootstrap"),
    "config": ("omnibase_core.cli.cli_config", "config_group"),
    "refresh-credentials": (
        "omnibase_core.cli.cli_refresh_credentials",
        "refresh_credentials",
    ),
    "hooks": ("omnibase_core.cli.cli_hooks", "hooks_group"),
}


class _LazyCoreCommandGroup(click.Group):
    """Lazy imports; lists customer groups only unless switched, resolves every group (OMN-26518)."""

    def __init__(
        self,
        *args: object,
        lazy_commands: dict[str, tuple[str, str]] | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._lazy_commands: dict[str, tuple[str, str]] = dict(lazy_commands or {})
        # onex.cli entry points advertised but not yet loaded, by command name.
        self._lazy_extensions: dict[str, EntryPoint] = {}

    def list_commands(self, ctx: click.Context) -> list[str]:
        names = set(super().list_commands(ctx))
        names.update(self._lazy_commands)
        names.update(self._lazy_extensions)
        return sorted(filter(_surface.command_is_visible, names))

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        if _surface.command_is_visible(cmd_name, ctx.meta):
            return _surface.customer_view(cmd_name, self._load(ctx, cmd_name))
        # Hidden is unlisted, not unregistered (click hidden=True semantics).
        return _surface.resolve_hidden_command(self, ctx, cmd_name)

    def format_commands(
        self, ctx: click.Context, formatter: click.HelpFormatter
    ) -> None:
        """List commands; a declared help line replaces importing the extension (OMN-26615)."""
        helps = {
            e.name: click.Command(e.name, help=e.value)
            for e in _entry_points(group=_HELP_GROUP)
            if e.name in self._lazy_extensions and hasattr(e, "value")
        }
        self.commands.update(helps)
        try:
            _surface.write_command_sections(self, ctx, formatter)
        finally:
            for name in helps:
                del self.commands[name]

    def _load(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        command = super().get_command(ctx, cmd_name)
        if command is not None:
            return command
        extension = self._lazy_extensions.get(cmd_name)
        if extension is not None:
            resolved_extension = _load_extension_command(extension)
            self.add_command(resolved_extension, cmd_name)
            del self._lazy_extensions[cmd_name]
            return resolved_extension
        target = self._lazy_commands.get(cmd_name)
        if target is None:
            return None
        module_path, attr_name = target
        module = importlib.import_module(module_path)
        resolved = getattr(module, attr_name)
        if not isinstance(resolved, (click.Command, click.Group)):
            raise ModelOnexError(
                f"the built-in command {cmd_name!r} resolved to "
                f"{type(resolved).__name__} from "
                f"'{module_path}.{attr_name}', not a click.Command or "
                "click.Group. This is a packaging defect in omnibase_core "
                "itself, not a plugin.",
                error_code=EnumCoreErrorCode.REGISTRY_VALIDATION_FAILED,
            )
        self.add_command(resolved, cmd_name)
        return resolved


def _interactive_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


@click.group(cls=_LazyCoreCommandGroup, invoke_without_command=True)
@click.option(
    "--version",
    is_flag=True,
    callback=print_version,
    expose_value=False,
    is_eager=True,
    help="Show the version and exit.",
)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    default=False,
    help="Enable verbose output.",
)
@click.pass_context
def cli(ctx: click.Context, verbose: bool) -> None:
    """onex: send coding tasks to the model that fits them.

    Start: onex (opens the onex TUI) or onex setup.

    \b
    Everyday:
        onex delegate "explain this regex"   send one task to your models
        onex models add <provider>           add a model
        onex models test                     check that your models answer
        onex doctor                          check this computer
        onex --version                       show the version

    \b
    For developers:
        onex validate src/                   check onex compliance
        onex info                            show the Python path and packages
        onex --verbose health                show each health check in detail

    -v, --verbose adds detail to validate, info and health.
    """
    ctx.ensure_object(dict)
    ctx.obj["verbose"] = verbose

    if ctx.invoked_subcommand is None:
        # OMN-23413: in a terminal, `onex` alone opens a package's `tui`; else help.
        ctx.meta[_surface.bare_onex_meta_key] = True  # tui is the program's own pick
        tui = cli.get_command(ctx, "tui") if _interactive_terminal() else None
        ctx.invoke(tui) if tui is not None else click.echo(ctx.get_help())


# Populated post-construction (rather than via a decorator kwarg) so the
# forwarding contract of click's own ``**attrs`` plumbing through
# ``click.group()`` -> ``click.command()`` -> ``Command.__init__`` is never a
# question: this is a plain attribute assignment on the already-built group.
cli._lazy_commands = _LAZY_BUILTIN_COMMANDS


@cli.command()
@click.argument(
    "directories",
    nargs=-1,
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    required=False,
)
@click.option(
    "--strict",
    is_flag=True,
    default=False,
    help="Enable strict validation mode.",
)
@click.option(
    "--quiet",
    "-q",
    is_flag=True,
    default=False,
    help="Quiet output (errors only).",
)
@click.pass_context
def validate(
    ctx: click.Context,
    directories: tuple[Path, ...],
    strict: bool,
    quiet: bool,
) -> None:
    """Validate onex compliance for directories.

    Runs ONEX architecture and pattern validation on the specified
    directories. If no directories are provided, defaults to 'src/'.

    \b
    Examples:
        onex validate
        onex validate src/ tests/
        onex validate --strict src/
    """
    # Function-local (OMN-19444): emit_log_event_sync is used only inside this
    # command. At module level it pulled in omnibase_core.logging.logging_emit
    # -> omnibase_core.models.core (and the whole contract/orchestrator/event
    # model tree beneath it) on EVERY onex invocation, whether or not
    # ``validate`` was the command being run (measured ~1.9-4.5s, depending on
    # what else the interpreter had already imported).
    from omnibase_core.logging.logging_structured import emit_log_event_sync

    verbose = ctx.obj.get("verbose", False)

    # Default to ONEX_SRC_DIR or src/ if no directories specified
    if not directories:
        env_src_dir = os.environ.get("ONEX_SRC_DIR")
        default_path = Path(env_src_dir) if env_src_dir else Path("src/")
        if default_path.exists():
            directories = (default_path,)
        else:
            message = f"No directories specified and default '{default_path}' not found"
            emit_log_event_sync(
                EnumLogLevel.ERROR,
                "No directories specified and no default source directory found",
                {"cwd": str(Path.cwd()), "onex_src_dir": env_src_dir},
            )
            raise click.ClickException(message)

    if verbose and not quiet:
        emit_log_event_sync(
            EnumLogLevel.INFO,
            "Starting ONEX validation",
            {
                "directories": [str(d) for d in directories],
                "strict": strict,
            },
        )

    # OMN-16680: declared OUTSIDE the try because `ctx.exit()` must be called
    # outside it. `ctx.exit()` signals completion by raising
    # `click.exceptions.Exit`, which subclasses RuntimeError and was therefore
    # caught by the `except Exception` catch-all below and re-raised as
    # `ClickException("Unexpected error: EnumCLIExitCode.SUCCESS")`. That made
    # exit code 1 the only reachable outcome of `onex validate` on ANY input,
    # including a fully clean tree.
    overall_success = True

    try:
        # Import validation suite lazily to avoid circular imports
        from omnibase_core.validation.validator_cli import ServiceValidationSuite

        suite = ServiceValidationSuite()

        for directory in directories:
            if not quiet:
                click.echo(f"Validating {directory}...")

            results = suite.run_all_validations(directory, strict=strict)

            for validation_type, result in results.items():
                _display_validation_result(
                    validation_type, result, verbose=verbose, quiet=quiet
                )
                if not result.is_valid:
                    overall_success = False

        if not quiet:
            if overall_success:
                click.echo(click.style("All validations passed!", fg="green"))
            else:
                click.echo(click.style("Validation failures detected.", fg="red"))

    except ModelOnexError as e:
        emit_log_event_sync(
            EnumLogLevel.ERROR,
            "Validation failed with ONEX error",
            {"error_code": str(e.error_code), "message": e.message},
        )
        raise click.ClickException(str(e)) from e
    except (
        Exception
    ) as e:  # catch-all-ok: CLI catch-all for user-friendly error messages
        # Catches unexpected errors in validation pipeline
        # Examples: FileNotFoundError (missing files), PermissionError (access denied),
        # OSError (disk issues), RuntimeError (validation logic bugs)
        # All other exceptions are converted to user-friendly ClickException
        emit_log_event_sync(
            EnumLogLevel.ERROR,
            "Unexpected error during validation",
            {"error": str(e), "type": type(e).__name__},
        )
        raise click.ClickException(f"Unexpected error: {e}") from e

    ctx.exit(EnumCLIExitCode.SUCCESS if overall_success else EnumCLIExitCode.ERROR)


def _display_validation_result(
    validation_type: str,
    result: ModelValidationResult[None],
    verbose: bool = False,
    quiet: bool = False,
) -> None:
    """Display validation result.

    Args:
        validation_type: Type of validation performed.
        result: The validation result.
        verbose: Whether to show verbose output.
        quiet: Whether to suppress non-error output.
    """
    if quiet and result.is_valid:
        return

    status_icon = (
        click.style("PASS", fg="green")
        if result.is_valid
        else click.style("FAIL", fg="red")
    )
    click.echo(f"  [{status_icon}] {validation_type}")

    if verbose or not result.is_valid:
        if result.metadata:
            click.echo(f"       Files processed: {result.metadata.files_processed}")

        if result.errors:
            error_count = len(result.errors)
            click.echo(f"       Issues: {error_count}")
            if verbose:
                for error in result.errors[:MAX_ERRORS_DISPLAYED]:
                    click.echo(f"         - {error}")
                if error_count > MAX_ERRORS_DISPLAYED:
                    click.echo(
                        f"         ... and {error_count - MAX_ERRORS_DISPLAYED} more"
                    )


@cli.command()
@click.pass_context
def info(ctx: click.Context) -> None:
    """Display information about onex.

    Shows version, Python version, and package information.
    """
    verbose = ctx.obj.get("verbose", False)

    click.echo(f"omnibase_core version: {get_version(('omnibase_core',))}")
    click.echo(f"Python version: {sys.version.split()[0]}")

    if verbose:
        click.echo(f"Python path: {sys.executable}")
        click.echo(f"Working directory: {Path.cwd()}")

        # Show installed dependencies
        try:
            from importlib.metadata import distributions

            onex_packages = [
                d
                for d in distributions()
                if d.metadata.get("Name", "").startswith("omnibase")
            ]
            if onex_packages:
                click.echo("\nInstalled ONEX packages:")
                for pkg in onex_packages:
                    click.echo(f"  - {pkg.metadata['Name']} {pkg.version}")
        except (AttributeError, ImportError, KeyError, TypeError) as e:
            # Show error in verbose mode for debugging (this block only runs when verbose=True)
            # ImportError: metadata module not available
            # KeyError: metadata field missing (e.g., "Name")
            # AttributeError: malformed package object missing .version
            # TypeError: iteration/comparison issues with malformed metadata
            click.echo(
                click.style(
                    f"\nWarning: Could not list ONEX packages: {e}", fg="yellow"
                )
            )


@cli.command()
@click.option(
    "--strict",
    is_flag=True,
    default=False,
    help="Fail on duplicate entry-point names.",
)
@click.pass_context
def discover(ctx: click.Context, strict: bool) -> None:
    """Discover external ONEX nodes registered via entry points."""
    from omnibase_core.discovery.discovery_external_nodes import (
        discover_external_nodes,
    )
    from omnibase_core.errors.error_node_discovery import NodeDiscoveryError

    verbose = ctx.obj.get("verbose", False)
    try:
        nodes = discover_external_nodes(strict=strict)
    except NodeDiscoveryError as e:
        raise click.ClickException(str(e)) from e

    if not nodes:
        click.echo("No external ONEX nodes found.")
        return

    click.echo(f"Found {len(nodes)} external ONEX node(s):")
    for name, node in sorted(nodes.items()):
        click.echo(f"  {name} ({node.package_name} {node.package_version})")
        if verbose:
            click.echo(f"    Entry point: {node.entry_point_value}")


@cli.command()
@click.option(
    "--component",
    "-c",
    type=str,
    default=None,
    help="Specific component to check health for.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Output results as structured JSON.",
)
@click.pass_context
def health(ctx: click.Context, component: str | None, as_json: bool) -> None:
    """Check health status of onex components.

    Performs basic health checks on ONEX infrastructure including
    Kafka reachability. Use --json for structured output.
    """
    verbose = ctx.obj.get("verbose", False)

    if not as_json:
        click.echo("ONEX Health Check")
        click.echo("-" * 40)

    checks = [
        ("Core imports", _check_core_imports),
        ("Validation system", _check_validation_system),
        ("Error handling", _check_error_handling),
        ("Kafka reachability", _check_kafka_reachable),
    ]

    available_components = [name for name, _ in checks]

    if component:
        checks = [
            (name, func) for name, func in checks if component.lower() in name.lower()
        ]
        if not checks:
            if as_json:
                click.echo(
                    _json.dumps(
                        {
                            "error": f"No health checks match component filter: '{component}'",
                            "available_components": available_components,
                        },
                        indent=2,
                    )
                )
            else:
                click.echo(
                    click.style(
                        f"No health checks match component filter: '{component}'",
                        fg="red",
                    )
                )
                partial_matches = _find_partial_matches(component, available_components)
                if partial_matches:
                    click.echo("\nDid you mean:")
                    for match in partial_matches:
                        click.echo(f"  - '{match}'")
                click.echo("\nAvailable components:")
                for comp_name in available_components:
                    click.echo(f"  - {comp_name}")
                click.echo(
                    "\nHint: Use a partial match, e.g., 'onex health --component core'"
                )
            ctx.exit(EnumCLIExitCode.ERROR)

    all_healthy = True
    results: list[dict[str, str | bool]] = []

    for check_name, check_func in checks:
        try:
            is_healthy, message = check_func()
            if not as_json:
                status = click.style(
                    "OK" if is_healthy else "FAIL", fg="green" if is_healthy else "red"
                )
                click.echo(f"  [{status}] {check_name}")
                if verbose or not is_healthy or _KAFKA_SKIPPED_PREFIX in message:
                    click.echo(f"       {message}")
            results.append(
                {"name": check_name, "healthy": is_healthy, "message": message}
            )
            if not is_healthy:
                all_healthy = False
        except Exception:  # noqa: BLE001  # catch-all-ok: health checks must not crash CLI
            message = _plain_failure(check_name)
            if not as_json:
                click.echo(f"  [{click.style('FAIL', fg='red')}] {check_name}")
                click.echo(f"       {message}")
            results.append({"name": check_name, "healthy": False, "message": message})
            all_healthy = False

    if as_json:
        click.echo(
            _json.dumps(
                {
                    "overall": "healthy" if all_healthy else "unhealthy",
                    "checks": results,
                },
                indent=2,
            )
        )
    else:
        click.echo("-" * 40)
        if all_healthy:
            click.echo(click.style("All health checks passed!", fg="green"))
        else:
            click.echo(click.style("Some health checks failed.", fg="red"))

    ctx.exit(EnumCLIExitCode.SUCCESS if all_healthy else EnumCLIExitCode.ERROR)


def _find_partial_matches(
    filter_text: str, available_components: list[str]
) -> list[str]:
    """Find components that partially match the filter text.

    Uses multiple matching strategies:
    1. Component name contains any word from the filter
    2. Filter contains any word from the component name
    3. Common substring matching (minimum 3 characters)

    Args:
        filter_text: The user-provided filter string.
        available_components: List of available component names.

    Returns:
        List of component names that partially match, sorted by relevance.
    """
    matches: list[str] = []
    filter_lower = filter_text.lower()
    filter_words = set(filter_lower.replace("_", " ").replace("-", " ").split())

    for comp_name in available_components:
        comp_lower = comp_name.lower()
        comp_words = set(comp_lower.replace("_", " ").replace("-", " ").split())

        # Strategy 1: Any filter word appears in any component word
        for filter_word in filter_words:
            if len(filter_word) >= 3:  # Skip very short words
                for comp_word in comp_words:
                    if filter_word in comp_word or comp_word in filter_word:
                        if comp_name not in matches:
                            matches.append(comp_name)
                        break
                if comp_name in matches:
                    break

        # Strategy 2: Significant substring overlap (min 3 chars)
        if comp_name not in matches:
            # Check if filter shares a significant substring with component
            for i in range(len(filter_lower) - 2):
                substring = filter_lower[i : i + 3]
                if substring in comp_lower:
                    matches.append(comp_name)
                    break

    return matches


def _check_core_imports() -> tuple[bool, str]:
    """Check that core imports work.

    Returns:
        Tuple of (is_healthy, message).
    """
    try:
        from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
        from omnibase_core.errors.model_onex_error import ModelOnexError

        # Verify we can use the imports
        _ = EnumCoreErrorCode.VALIDATION_ERROR
        _ = ModelOnexError

        return True, "Core imports successful"
    except ImportError:
        return False, _plain_failure("Core imports")


def _check_validation_system() -> tuple[bool, str]:
    """Check that validation system is available.

    Returns:
        Tuple of (is_healthy, message).
    """
    try:
        from omnibase_core.validation.validator_cli import ServiceValidationSuite

        suite = ServiceValidationSuite()
        validator_count = len(suite.validators)
        return True, "Validation system ready"
    except ImportError:
        return False, _plain_failure("Validation system")
    except PYDANTIC_MODEL_ERRORS:
        # AttributeError: suite missing .validators attribute
        # TypeError: validators not iterable
        # ValueError: validation configuration error
        return False, _plain_failure("Validation system")


def _check_error_handling() -> tuple[bool, str]:
    """Check that error handling system works.

    Returns:
        Tuple of (is_healthy, message).
    """
    try:
        from omnibase_core.enums.enum_core_error_code import EnumCoreErrorCode
        from omnibase_core.errors.model_onex_error import ModelOnexError

        # Create and catch a test error
        try:
            raise ModelOnexError(
                error_code=EnumCoreErrorCode.VALIDATION_ERROR,
                message="Test error",
            )
        except ModelOnexError:
            pass

        return True, "Error handling system operational"
    except (AttributeError, ImportError, TypeError):
        # ImportError: module not available
        # AttributeError: missing expected enum value or class attribute
        # TypeError: error class instantiation failure
        return False, _plain_failure("Error handling")


_HEALTH_EFFECT = importlib.import_module(
    "omnibase_core.nodes.node_cli_commands_effect.handler"
)

_KAFKA_SKIPPED_PREFIX = _HEALTH_EFFECT.kafka_skipped_prefix


def _plain_failure(check_name: str) -> str:
    """Fixed plain words and a Fix line; never the exception text."""
    return str(_HEALTH_EFFECT.plain_failure(check_name))


def _check_kafka_reachable() -> tuple[bool, str]:
    """Delegate the health check to its contract-bound EFFECT handler."""
    healthy, message = _HEALTH_EFFECT.check_kafka_reachable(
        os.environ.get("KAFKA_BOOTSTRAP_SERVERS")
    )
    return bool(healthy), str(message)


# Every built-in core command above (compliance, composition-report,
# contract, demo, db, spdx, validate-shape, new, init, registry, doctor,
# install, uninstall-package, scaffold-channel-adapter, port-openclaw, run,
# run-node, pack, bootstrap, config, refresh-credentials, hooks) is
# registered lazily via _LAZY_BUILTIN_COMMANDS above (OMN-19444), not
# imported and attached here.

# --------------------------------------------------------------------------
# onex.cli extension discovery (OMN-16967)
# --------------------------------------------------------------------------
#
# Packages contribute subcommands by advertising them in the ``onex.cli``
# entry-point group; installing the package is what makes its command exist.
# That is the registration contract for every CLI surface that lives outside
# this repo (``onex kafka`` from omnibase_infra, ``onex market`` and
# ``onex cloud`` from omnimarket), and it is what lets those repos add commands
# without a circular import back into omnibase_core.
#
# THIS LOADER FAILS LOUD, AND THAT IS THE POINT (2026-08-29 operator ruling).
# It previously logged a warning and skipped on every failure mode below. A
# skipped registration is invisible: the CLI starts fine, the command is simply
# absent, and the log line lands in a stream nobody reads during an install. The
# operator named this drift class directly — features get built outside
# entry-point registration *because nothing enforces the binding*. A malformed
# registration is a packaging defect in an installed distribution, so it is
# raised at import time, where whoever installed the package is standing.
#
# Three malformed shapes, all fatal:
#   * the target does not import / the attribute is missing;
#   * the target is not a click.Command or click.Group;
#   * the name is already taken (by a core command or by another distribution).
#
# The conflict case deserves its own note: click's ``add_command`` would let a
# second registration silently REPLACE the first, and ``entry_points`` has no
# defined ordering across distributions. Skipping and overwriting are both wrong
# — one of the two commands would win nondeterministically, per machine. Naming
# the collision is the only honest option.
#
# OMN-19444 narrows WHEN the load-time shapes raise, not WHETHER: the live CLI
# registers extensions lazily (``register_lazy_cli_extensions``), so a collision
# still raises at import, and an unloadable or non-click target raises when
# click resolves that name or when the root listing renders every command.
# ``load_cli_extensions`` below keeps the original eager contract.
#
# Security note: entry points are resolved from pip-installed packages, whose
# trust boundary is the Python environment itself. Loading is limited to the
# installed package set — no arbitrary code is executed from untrusted sources.
from importlib.metadata import EntryPoint
from importlib.metadata import entry_points as _entry_points

_CLI_EXTENSION_GROUP = "onex.cli"
# A package declares its command's one-line help here (entry name = command name,
# value = the help text) so ``--help`` reads metadata instead of importing it.
_HELP_GROUP = "onex.cli.help"


def _origin_of(entry_point: EntryPoint) -> str:
    dist = entry_point.dist
    return dist.name if dist is not None else "an unknown distribution"


def _label(entry_point: EntryPoint) -> str:
    group = getattr(entry_point, "group", _CLI_EXTENSION_GROUP)
    return f"the '{group}' entry point '{entry_point.name}' (from {_origin_of(entry_point)})"


def _load_extension_command(entry_point: EntryPoint) -> click.Command:
    """Load one ``onex.cli`` entry point and check it names a click command.

    Raises:
        ModelOnexError: If the target fails to load or is not a click command.
    """
    try:
        command = entry_point.load()
        # boundary-ok: entry points are provided by pip-installed packages.
    except Exception as exc:
        raise ModelOnexError(
            f"{_label(entry_point)} points at "
            f"'{entry_point.value}', which failed to load: "
            f"{type(exc).__name__}: {exc}. The command it advertises does "
            f"not exist, so this is a packaging defect in {_origin_of(entry_point)}, not a "
            f"CLI fault.",
            error_code=EnumCoreErrorCode.IMPORT_ERROR,
        ) from exc
    if not isinstance(command, (click.Command, click.Group)):
        raise ModelOnexError(
            f"{_label(entry_point)} resolved to "
            f"{type(command).__name__}, not a click.Command or click.Group. "
            f"'{entry_point.value}' must name a click command object.",
            error_code=EnumCoreErrorCode.REGISTRY_VALIDATION_FAILED,
        )
    return command


def _collision_error(entry_point: EntryPoint) -> ModelOnexError:
    return ModelOnexError(
        f"{_label(entry_point)} collides with a "
        f"command that is already registered. Entry points have no defined "
        f"order across distributions, so allowing this would make which "
        f"'onex {entry_point.name}' runs depend on the machine. Rename "
        f"one of them.",
        error_code=EnumCoreErrorCode.DUPLICATE_REGISTRATION,
    )


# load_cli_extensions: ``group`` is the root CLI the extensions attach to;
# ``extension_points`` are normally the live ``onex.cli`` group, injected so the
# failure modes are testable without installing a broken distribution. Returns
# the names attached, in the order processed. Raises ModelOnexError if any entry
# point fails to load, resolves to something that is not a click command, or
# claims a name that is already registered. Never partial-and-silent: a command
# that was advertised and did not arrive is reported, not skipped.
def load_cli_extensions(
    group: click.Group,
    extension_points: Iterable[EntryPoint],
) -> list[str]:
    """Attach every advertised ``onex.cli`` extension to ``group``, or raise."""
    attached: list[str] = []
    for entry_point in extension_points:
        command = _load_extension_command(entry_point)
        if entry_point.name in group.commands:
            raise _collision_error(entry_point)
        group.add_command(command, entry_point.name)
        attached.append(entry_point.name)

    return attached


def register_lazy_cli_extensions(
    group: _LazyCoreCommandGroup,
    extension_points: Iterable[EntryPoint],
) -> list[str]:
    """Advertise every ``onex.cli`` extension on ``group`` without loading any.

    Each extension loads on first resolution of its name (``onex delegate``
    imports only delegate's own tree), or when the root listing renders every
    command. Name collisions are decided from entry-point metadata alone, so
    they still raise here, at import, before any extension code runs. A
    malformed extension raises from :func:`_load_extension_command` when it is
    resolved; it is never skipped.

    Raises:
        ModelOnexError: If an entry point claims a name already taken by a core
            command (eager or lazy) or by another extension.
    """
    attached: list[str] = []
    for entry_point in extension_points:
        name = entry_point.name
        if name in {*group.commands, *group._lazy_commands, *group._lazy_extensions}:
            raise _collision_error(entry_point)
        group._lazy_extensions[name] = entry_point
        attached.append(name)
    return attached


register_lazy_cli_extensions(cli, _entry_points(group=_CLI_EXTENSION_GROUP))

if __name__ == "__main__":
    cli()
