"""Unified benchmark command line entrypoint."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from solverforge_bench.config import (
    BenchmarkConfigError,
    RUN_KIND_CHOICES,
    apply_benchmark_config,
    config_path_from_argv,
    finalize_benchmark_defaults,
    finalize_run_catalog,
    load_benchmark_config,
)
from solverforge_bench.presentation.console import (
    DisplaySession,
    default_solver_mirroring,
    journal_from_env,
    requested_mode,
    resolve_session_mode,
    uses_console_stream_logging,
)
from solverforge_bench.presentation.display import DISPLAY_MODES
from solverforge_bench.registry import canonical_specs
from solverforge_bench.redaction import redact_sensitive_command_args
from solverforge_bench.runner import run_benchmark
from solverforge_bench.validation import validate_unique_solvers

LOGGER = logging.getLogger(__name__)


class _DisplayLost:
    """One-shot guard: a presentation failure must never fail a benchmark."""

    def __init__(self) -> None:
        self.warned = False

    def send(self, session: DisplaySession, event: dict[str, object]) -> None:
        try:
            session.send(event)
        except Exception as exc:
            if self.warned:
                return
            self.warned = True
            print(
                f"warning: display stream disabled after {exc.__class__.__name__}; "
                "the benchmark continues and file logging is unaffected",
                file=sys.stderr,
            )


def main(
    argv: list[str] | None = None, *, default_benchmark: str | None = None
) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if default_benchmark and (not argv or argv[0].startswith("-")):
        argv = [default_benchmark, *argv]
    command_args = redact_sensitive_command_args(argv)

    repo_root = Path(__file__).resolve().parents[2]
    specs = canonical_specs()
    benchmark_names = {spec.name for spec in specs}
    try:
        config = load_benchmark_config(
            config_path_from_argv(argv), benchmark_names=benchmark_names
        )
    except BenchmarkConfigError as exc:
        raise SystemExit(str(exc)) from exc
    if not _benchmark_from_argv(argv, benchmark_names) and config.benchmark:
        argv = [config.benchmark, *argv]

    parser = argparse.ArgumentParser(description="Run SolverForge benchmark suites.")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="TOML benchmark configuration file.",
    )
    subparsers = parser.add_subparsers(dest="benchmark", required=True)

    shared_parent = argparse.ArgumentParser(add_help=False)
    shared_parent.add_argument(
        "--config",
        type=Path,
        default=None,
        help="TOML benchmark configuration file.",
    )
    shared_parent.add_argument(
        "--solver",
        action="append",
        choices=None,
        help="Solver to run. Repeat to include multiple solvers.",
    )
    shared_parent.add_argument(
        "--time-limits",
        nargs="+",
        type=int,
        help=(
            "Benchmark budgets in seconds. These are passed to solvers, "
            "not used as hard kill deadlines."
        ),
    )
    shared_parent.add_argument(
        "--wall-time-tolerance",
        type=float,
        default=None,
        help="Flag wall_time_over_limit when actual time exceeds time_limit * tolerance.",
    )
    shared_parent.add_argument(
        "--watchdog-multiplier",
        type=float,
        default=None,
        help="Watchdog containment multiplier applied to the nominal budget.",
    )
    shared_parent.add_argument(
        "--watchdog-grace-seconds",
        type=float,
        default=None,
        help="Minimum watchdog grace above the nominal budget.",
    )
    shared_parent.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output CSV path. Defaults to the benchmark data directory.",
    )
    shared_parent.add_argument(
        "--run-kind",
        choices=RUN_KIND_CHOICES,
        default=None,
        help="Catalog label for this benchmark run.",
    )
    shared_parent.add_argument(
        "--nightly",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Mark this run as a scheduled nightly run.",
    )
    shared_parent.add_argument(
        "--release-tag",
        default=None,
        help="SolverForge release tag for run-kind=tag snapshots.",
    )
    shared_parent.add_argument(
        "--save-postgres",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Persist benchmark run metadata and result rows to PostgreSQL.",
    )
    shared_parent.add_argument(
        "--postgres-url",
        default=None,
        help=(
            "PostgreSQL connection URL. Also enables PostgreSQL saving. "
            "Defaults to BENCH_DATABASE_URL, DATABASE_URL, or local postgres."
        ),
    )
    shared_parent.add_argument(
        "--log-level",
        default=None,
        help="Benchmark log level. Defaults to INFO.",
    )
    shared_parent.add_argument(
        "--log-dir",
        type=Path,
        default=None,
        help=(
            "Parent directory for run-scoped logs. Defaults to "
            "logs/<benchmark>_<run_stamp>/."
        ),
    )
    shared_parent.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help="Explicit benchmark run log path.",
    )
    shared_parent.add_argument(
        "--display",
        choices=DISPLAY_MODES,
        default=None,
        help=(
            "Terminal presentation mode. Defaults to BENCH_DISPLAY, then "
            "auto: live dashboard on a terminal, machine output when "
            "redirected."
        ),
    )
    shared_parent.add_argument(
        "--show-solver-output",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Mirror solver stdout/stderr to the benchmark console.",
    )
    shared_parent.add_argument(
        "--capture-solver-output",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Write solver stdout/stderr to per-solver log files.",
    )

    for spec in specs:
        subparser = subparsers.add_parser(
            spec.name,
            parents=[shared_parent],
            help=f"Run the {spec.name} benchmark.",
        )
        spec.configure_parser(subparser)
        subparser.set_defaults(spec=spec)

    args = parser.parse_args(argv)
    run_kind_from_cli = args.run_kind is not None
    release_tag_from_cli = args.release_tag is not None
    postgres_url_from_cli = args.postgres_url is not None
    save_postgres_from_cli = args.save_postgres is not None
    # Presentation precedence: CLI flag, then BENCH_DISPLAY environment
    # (Make level), then explicit TOML, then defaults below.
    if args.display is None:
        args.display = requested_mode(None)
    apply_benchmark_config(args, config)
    mode = resolve_session_mode(args.display)
    args.display_mode = mode
    args.console_stream_logging = uses_console_stream_logging(mode)
    finalize_benchmark_defaults(
        args,
        postgres_url_enables_save=postgres_url_from_cli and not save_postgres_from_cli,
        show_solver_output_default=default_solver_mirroring(mode),
    )
    if mode == "live" and args.show_solver_output:
        print(
            "warning: show_solver_output is enabled, so raw solver stdout/stderr "
            "will interleave with the live dashboard; set "
            "[logging] show_solver_output = false in the config or use "
            "--no-show-solver-output / BENCH_DISPLAY=plain",
            file=sys.stderr,
        )
    try:
        finalize_run_catalog(
            args,
            run_kind_from_cli=run_kind_from_cli,
            release_tag_from_cli=release_tag_from_cli,
        )
    except BenchmarkConfigError as exc:
        raise SystemExit(str(exc)) from exc
    args.argv = command_args
    args.run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    args.repo_root = repo_root
    args.benchmark_root = _benchmark_root(repo_root, args.spec.name)
    _validate_solvers(args)
    session = DisplaySession(mode, benchmark=args.spec.name, journal=journal_from_env())
    display = _DisplayLost()

    def publish(event: dict[str, object]) -> None:
        display.send(session, event)

    def safe_close(status: int, lines: list[str]) -> None:
        # A presentation teardown failure must never change a benchmark's
        # exit status or swallow the machine-readable output.
        try:
            session.close(status=status, machine_lines=lines)
        except Exception as exc:
            if session.renders:
                for line in lines:
                    print(line)
            if not display.warned:
                display.warned = True
                print(
                    f"warning: display teardown failed ({exc.__class__.__name__}); "
                    "the benchmark result is unaffected",
                    file=sys.stderr,
                )

    try:
        output_path = run_benchmark(
            args.spec,
            args,
            publisher=publish if session.renders or session.reporter else None,
        )
    except KeyboardInterrupt:
        safe_close(130, [])
        print("interrupted", file=sys.stderr)
        raise SystemExit(130) from None
    except SystemExit:
        safe_close(1, [])
        raise
    except Exception:
        LOGGER.exception("benchmark_failed benchmark=%s", args.spec.name)
        safe_close(1, [])
        raise
    machine_lines = [str(output_path)]
    if getattr(args, "log_path", None):
        machine_lines.append(f"log_path={args.log_path}")
    if getattr(args, "postgres_run_id", None):
        machine_lines.append(f"postgres_run_id={args.postgres_run_id}")
    if session.renders:
        # session.close() writes the producer_exit sentinel with the machine
        # tail; the renderer prints those lines after the summary. Raw prints
        # here would corrupt its terminal region.
        safe_close(0, machine_lines)
    else:
        for line in machine_lines:
            print(line)
        safe_close(0, machine_lines)


def _benchmark_root(repo_root: Path, benchmark_name: str) -> Path:
    if benchmark_name == "cvrp":
        return repo_root / "list-variable" / "cvrp"
    if benchmark_name == "employee-scheduling":
        return repo_root / "scalar-variable" / "employee-scheduling"
    if benchmark_name == "job-shop-scheduling":
        return repo_root / "scalar-variable" / "job-shop-scheduling"
    if benchmark_name == "hospital-scale":
        return repo_root / "huge-scale" / "hospital-scale"
    if benchmark_name == "delivery-scale":
        return repo_root / "huge-scale" / "delivery-scale"
    raise ValueError(f"Unknown benchmark: {benchmark_name}")


def _benchmark_from_argv(argv: list[str], benchmark_names: set[str]) -> str | None:
    return next((value for value in argv if value in benchmark_names), None)


def _validate_solvers(args: argparse.Namespace) -> None:
    if not args.solver:
        return
    try:
        validate_unique_solvers(args.solver)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    invalid = [
        solver for solver in args.solver if solver not in args.spec.available_solvers
    ]
    if invalid:
        available = ", ".join(args.spec.available_solvers)
        raise SystemExit(
            f"Unknown solver(s): {', '.join(invalid)}. Available: {available}"
        )


if __name__ == "__main__":
    main()
