#!/usr/bin/env python3.14
"""Animated presentation preview: replay a synthetic benchmark run.

Feeds fixture events through the real renderer process at realistic pacing, so
the live dashboard animates (attempt clocks tick, results land, the progress
bar advances) and the permanent summary prints at the end — without running
any solver. Requires an interactive terminal; redirected runs exit with a
hint instead of pretending to animate.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from solverforge_bench.presentation.console import renderer_argv  # noqa: E402
from solverforge_bench.presentation.transport import (  # noqa: E402
    EventPublisher,
    Journal,
    create_journal,
    write_journal_header,
)

SOLVERS = [
    {"name": "solverforge", "version": "0.32.2"},
    {"name": "pyvrp", "version": "0.14.1"},
    {"name": "ortools", "version": "9.15"},
]
CASES = [
    ("X-n101-k11", "100 customers"),
    ("X-n102-k12", "101 customers"),
]
# (instance, solver, cost, quality_ratio, wall_seconds, preview_seconds)
ATTEMPTS = [
    ("X-n101-k11", "solverforge", 27810, 1.0032, 1.01, 0.6),
    ("X-n101-k11", "pyvrp", 27925, 1.0073, 1.02, 0.7),
    ("X-n101-k11", "ortools", 28100, 1.0141, 1.03, 0.7),
    ("X-n101-k11", "solverforge", 26602, 1.0, 9.98, 4.0),
    ("X-n101-k11", "pyvrp", 26681, 1.0021, 9.99, 2.5),
    ("X-n101-k11", "ortools", 27043, 1.0157, 10.05, 2.5),
    ("X-n102-k12", "solverforge", 27040, 1.0029, 1.01, 0.6),
    ("X-n102-k12", "pyvrp", 27010, 1.0018, 1.02, 0.7),
    ("X-n102-k12", "ortools", 27420, 1.0172, 1.03, 0.7),
    ("X-n102-k12", "solverforge", 27040, 1.0029, 9.98, 3.0),
    ("X-n102-k12", "pyvrp", 26980, 1.0, 9.99, 2.5),
    ("X-n102-k12", "ortools", 27500, 1.0193, 10.04, 2.5),
]
BUDGETS = (1, 10)


def main() -> int:
    if not (sys.stdout.isatty() and sys.stderr.isatty()):
        print(
            "The animated preview needs an interactive terminal. "
            "Static frames: make verify-benchmark-presentation "
            "(then see build/presentation/*.txt)",
            file=sys.stderr,
        )
        return 2

    env_journal = os.environ.get("BENCH_DISPLAY_JOURNAL")
    if env_journal:
        # Running under scripts/run_benchmark_display.py: publish to its
        # journal; the launcher owns the renderer lifecycle.
        journal_file = Path(env_journal)
        journal = Journal(directory=journal_file.parent, path=journal_file)
        renderer = None
    else:
        journal = create_journal()
        # Liveness anchor: if the preview dies mid-replay, the renderer still
        # finalizes instead of waiting forever.
        write_journal_header(journal, producer_pid=os.getpid())
        renderer = subprocess.Popen(
            renderer_argv(journal),
            cwd=str(REPO_ROOT),
        )
    publisher = EventPublisher(journal, benchmark="cvrp")
    recorded = 0
    expected = len(ATTEMPTS)
    try:
        publisher.send(
            {
                "type": "run_planned",
                "benchmark": "cvrp",
                "title": "Capacitated Vehicle Routing",
                "category": "list_variable",
                "solvers": SOLVERS,
                "time_limits": list(BUDGETS),
                "expected_count": expected,
                "matrix_sha256": "preview",
                "run_kind": "quick",
                "nightly": False,
                "output_path": "list-variable/cvrp/data/benchmark_cvrp_preview.csv",
                "log_path": "logs/cvrp_preview/cvrp_preview.log",
                "solver_log_dir": "logs/cvrp_preview/solvers",
                "cpus": "0",
                "cases": [
                    {
                        "index": index,
                        "instance": instance,
                        "dataset": "X",
                        "dataset_set": "quick",
                        "instance_size": size,
                    }
                    for index, (instance, size) in enumerate(CASES)
                ],
            }
        )
        publisher.send(
            {
                "type": "persistence_opened",
                "csv_path": "list-variable/cvrp/data/benchmark_cvrp_preview.csv",
                "log_path": "logs/cvrp_preview/cvrp_preview.log",
                "postgres_run_id": None,
            }
        )
        time.sleep(1.0)
        current_case = None
        for index, (instance, solver, cost, ratio, wall, preview) in enumerate(
            ATTEMPTS
        ):
            budget = BUDGETS[0] if wall < 5 else BUDGETS[1]
            if instance != current_case:
                current_case = instance
                publisher.send(
                    {
                        "type": "case_started",
                        "index": CASES.index(
                            next(c for c in CASES if c[0] == instance)
                        ),
                        "total": len(CASES),
                        "dataset": "X",
                        "dataset_set": "quick",
                        "instance": instance,
                        "instance_size": next(
                            size for name, size in CASES if name == instance
                        ),
                    }
                )
            publisher.send(
                {
                    "type": "attempt_started",
                    "instance": instance,
                    "solver": solver,
                    "time_limit_seconds": budget,
                    "watchdog_seconds": round(budget * 1.25, 1),
                    "start_monotonic": time.monotonic(),
                }
            )
            time.sleep(preview)
            over_limit = wall > budget * 1.1
            publisher.send(
                {
                    "type": "attempt_finished",
                    "benchmark": "cvrp",
                    "instance": instance,
                    "solver": solver,
                    "time_limit_seconds": budget,
                    "termination_status": "solution_returned",
                    "run_error": None,
                    "hard_feasible": True,
                    "cost": cost,
                    "quality_ratio": ratio,
                    "actual_time_seconds": wall,
                    "wall_time_over_limit": over_limit,
                    "watchdog_killed": False,
                    "fair_start_valid": True,
                    "validation_error": None,
                    "reference_kind": "known_optimum",
                }
            )
            recorded += 1
        publisher.send(
            {
                "type": "run_completed",
                "recorded": recorded,
                "expected": expected,
                "elapsed_seconds": 271.0,
                "csv_path": "list-variable/cvrp/data/benchmark_cvrp_preview.csv",
                "log_path": "logs/cvrp_preview/cvrp_preview.log",
                "solver_log_dir": "logs/cvrp_preview/solvers",
                "postgres_run_id": None,
                "solver_versions": {s["name"]: s["version"] for s in SOLVERS},
            }
        )
    finally:
        publisher.close(
            status=0,
            machine_lines=[
                "list-variable/cvrp/data/benchmark_cvrp_preview.csv (preview fixture)",
                "log_path=logs/cvrp_preview/cvrp_preview.log",
            ],
        )

    # Wait for the renderer to print the summary and clean up (only when this
    # script spawned it; the launcher waits otherwise).
    if renderer is not None:
        deadline = time.monotonic() + 60.0
        while renderer.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        if renderer.poll() is None:
            renderer.terminate()
            return 1
    print(
        "preview finished — synthetic fixture data only; "
        "no benchmark was run and nothing was recorded"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
