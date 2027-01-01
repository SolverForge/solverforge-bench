#!/usr/bin/env python3.14
"""Deterministic presentation fixtures: render every designed screen state.

Synthetic event streams drive the real dashboard and summary renderers at
multiple terminal widths. No solver runs; the fixtures never touch benchmark
CSVs or the warehouse. ``--check`` asserts content markers and cell-width fit.
"""

from __future__ import annotations

import argparse
import io
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO_ROOT / "src")]

from rich.console import Console  # noqa: E402

from solverforge_bench.presentation.dashboard import (  # noqa: E402
    render_dashboard,
    set_render_hints,
)
from solverforge_bench.presentation.state import RunState  # noqa: E402
from solverforge_bench.presentation.summary import render_run_summary  # noqa: E402
from solverforge_bench.presentation.theme import build_theme  # noqa: E402

WIDTHS = (160, 120, 100, 80, 60)

SOLVERS = [
    {"name": "solverforge", "version": "0.32.2"},
    {"name": "solverforge-py", "version": "0.8.2"},
    {"name": "timefold", "version": "10.0.0"},
    {"name": "ortools", "version": "9.15"},
    {"name": "optimaru", "version": "0.19.1"},
]


def planned(
    benchmark: str = "cvrp",
    title: str = "Capacitated Vehicle Routing",
    solvers: list[dict[str, str]] | None = None,
    cases: int = 3,
    budgets: list[int] | None = None,
) -> dict[str, object]:
    return {
        "type": "run_planned",
        "benchmark": benchmark,
        "title": title,
        "category": "list_variable",
        "solvers": solvers or SOLVERS,
        "time_limits": budgets or [1, 10],
        "expected_count": cases * len(budgets or [1, 10]) * len(solvers or SOLVERS),
        "matrix_sha256": "fixture",
        "run_kind": "quick",
        "nightly": False,
        "output_path": "list-variable/cvrp/data/benchmark_cvrp_fixture.csv",
        "log_path": "logs/cvrp_fixture/cvrp_fixture.log",
        "solver_log_dir": "logs/cvrp_fixture/solvers",
        "cpus": "0",
        "cases": [
            {
                "index": index,
                "instance": f"X-n10{index + 1}-k1{index + 1}",
                "dataset": "X",
                "dataset_set": "quick",
                "instance_size": f"{100 + index} customers",
            }
            for index in range(cases)
        ],
    }


def attempt_start(
    instance: str, solver: str, budget: int = 10, ago: float = 0.0
) -> dict:
    return {
        "type": "attempt_started",
        "instance": instance,
        "solver": solver,
        "time_limit_seconds": budget,
        "watchdog_seconds": max(budget * 1.25, budget + 5),
        "start_monotonic": time.monotonic() - ago,
    }


def result(
    instance: str,
    solver: str,
    budget: int = 10,
    cost: int | None = 27000,
    ratio: float | None = 1.0,
    wall: float = 9.99,
    **overrides: object,
) -> dict:
    event: dict[str, object] = {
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
        "overshoot_seconds": max(0, wall - budget),
        "wall_time_over_limit": wall > budget * 1.1,
        "watchdog_killed": False,
        "fair_start_valid": True,
        "validation_error": None,
        "reference_kind": "known_optimum",
    }
    event.update(overrides)
    return event


def completed(recorded: int, expected: int, **overrides: object) -> dict:
    event: dict[str, object] = {
        "type": "run_completed",
        "recorded": recorded,
        "expected": expected,
        "elapsed_seconds": 271.0,
        "csv_path": "list-variable/cvrp/data/benchmark_cvrp_fixture.csv",
        "log_path": "logs/cvrp_fixture/cvrp_fixture.log",
        "solver_log_dir": "logs/cvrp_fixture/solvers",
        "postgres_run_id": None,
        "solver_versions": {s["name"]: s["version"] for s in SOLVERS},
    }
    event.update(overrides)
    return event


def _feed(events: list[dict]) -> RunState:
    state = RunState()
    for event in events:
        state.apply(event)
    return state


def fresh_run() -> list[dict]:
    return [
        planned(),
        {
            "type": "persistence_opened",
            "csv_path": "o.csv",
            "log_path": "l.log",
            "postgres_run_id": None,
        },
    ]


def mid_run() -> list[dict]:
    events = fresh_run()
    events.append(
        {
            "type": "case_started",
            "index": 1,
            "total": 3,
            "dataset": "X",
            "dataset_set": "quick",
            "instance": "X-n102-k12",
            "instance_size": "101 customers",
        }
    )
    events.append(attempt_start("X-n102-k12", "solverforge", ago=6.4))
    events.append(result("X-n102-k12", "pyvrp", cost=26681, ratio=1.0021, wall=9.99))
    events.append(result("X-n102-k12", "ortools", cost=27043, ratio=1.0157, wall=10.05))
    return events


def near_complete() -> list[dict]:
    events = mid_run()
    events.append(result("X-n101-k11", "solverforge", cost=26602, ratio=1.0, wall=9.98))
    events.append(result("X-n101-k11", "optimaru", cost=27100, ratio=1.019, wall=9.99))
    events.append(result("X-n102-k12", "timefold", cost=28100, ratio=1.013, wall=10.01))
    return events


def late_solver() -> list[dict]:
    events = mid_run()
    events.append(attempt_start("X-n102-k12", "solverforge", ago=10.31))
    events.append(result("X-n101-k11", "solverforge", wall=10.31))
    return events


def outside_tolerance() -> list[dict]:
    events = mid_run()
    events.append(attempt_start("X-n102-k12", "solverforge", ago=11.42))
    events.append(result("X-n101-k11", "solverforge", wall=11.42))
    return events


def watchdog() -> list[dict]:
    events = mid_run()
    events.append(
        result(
            "X-n101-k11",
            "solverforge",
            cost=None,
            ratio=None,
            wall=15.02,
            termination_status="watchdog_timeout",
            hard_feasible=False,
            watchdog_killed=True,
            run_error="watchdog terminated the worker",
        )
    )
    return events


def solver_error() -> list[dict]:
    events = mid_run()
    events.append(
        result(
            "X-n101-k11",
            "optimaru",
            cost=None,
            ratio=None,
            termination_status="adapter_error",
            hard_feasible=None,
            run_error="SegmentationFault in optimaru binary",
        )
    )
    return events


def validation_failure() -> list[dict]:
    events = mid_run()
    events.append(
        result(
            "X-n101-k11",
            "solverforge",
            validation_error="WrongCostError: validator recomputed 27001",
        )
    )
    return events


def completed_clean() -> list[dict]:
    events = [
        planned(
            cases=2,
            budgets=[10],
            solvers=[SOLVERS[0], {"name": "pyvrp", "version": "0.14.1"}],
        )
    ]
    events.extend(
        [
            result("X-n101-k11", "solverforge", cost=26602, ratio=1.0),
            result("X-n101-k11", "pyvrp", cost=26681, ratio=1.0021),
            result("X-n102-k12", "pyvrp", cost=27010, ratio=1.001),
            result("X-n102-k12", "solverforge", cost=27040, ratio=1.002),
        ]
    )
    events.append(completed(4, 4, elapsed_seconds=41.0))
    return events


def completed_with_issues() -> list[dict]:
    events = completed_clean()[:-2]
    events.append(
        result(
            "X-n102-k12",
            "solverforge",
            termination_status="no_solution",
            hard_feasible=False,
            cost=None,
            ratio=None,
            run_error="NoSolutionFoundError",
        )
    )
    events.append(completed(4, 4))
    return events


def failed_run() -> list[dict]:
    events = mid_run()
    events.append(
        {
            "type": "run_failed",
            "error_type": "OSError",
            "message": "PostgreSQL write failed while recording a result",
            "recorded": 3,
            "expected": 24,
            "csv_path": "o.csv",
            "log_path": "l.log",
        }
    )
    return events


def interrupted_run() -> list[dict]:
    events = mid_run()
    events.append(
        {
            "type": "run_interrupted",
            "recorded": 3,
            "expected": 24,
            "csv_path": "o.csv",
            "log_path": "l.log",
        }
    )
    return events


def _suite_planned(benchmark: str, title: str, cpus: str) -> dict:
    event = planned(benchmark=benchmark, title=title)
    event["cpus"] = cpus
    event["nightly"] = True
    event["run_kind"] = "candidate"
    return event


def nightly_wave1() -> list[dict]:
    events: list[dict] = []
    events.append(_suite_planned("hospital-scale", "Hospital Scale", "6"))
    events.append(_suite_planned("delivery-scale", "Delivery Scale", "8"))
    events.append(
        {
            "type": "attempt_started",
            "instance": "hs-s100000",
            "solver": "solverforge",
            "time_limit_seconds": 300,
            "watchdog_seconds": 375.0,
            "start_monotonic": time.monotonic() - 174.0,
            "benchmark": "hospital-scale",
        }
    )
    events.append(
        {
            "type": "case_started",
            "index": 0,
            "total": 4,
            "dataset": "hs",
            "dataset_set": "canonical",
            "instance": "hs-s100000",
            "instance_size": "100000 shifts / 10000 employees",
        }
    )
    return events


def nightly_wave2() -> list[dict]:
    events: list[dict] = []
    events.append(_suite_planned("cvrp", "Capacitated Vehicle Routing", "0"))
    events.append(_suite_planned("employee-scheduling", "Nurse Rostering", "2"))
    events.append(_suite_planned("job-shop-scheduling", "Job-Shop Scheduling", "4"))
    for benchmark, instance, solver, ago in (
        ("cvrp", "X-n219-k73", "solverforge", 128.0),
        ("employee-scheduling", "n050w8", "ortools", 136.0),
        ("job-shop-scheduling", "ta21", "solverforge", 229.0),
    ):
        events.append(
            {
                "type": "case_started",
                "index": 0,
                "total": 30,
                "dataset": "d",
                "dataset_set": "canonical",
                "instance": instance,
                "instance_size": None,
                "benchmark": benchmark,
            }
        )
        events.append(
            {
                "type": "attempt_started",
                "instance": instance,
                "solver": solver,
                "time_limit_seconds": 60,
                "watchdog_seconds": 75.0,
                "start_monotonic": time.monotonic() - ago,
                "benchmark": benchmark,
            }
        )
    return events


def nightly_partial_failure() -> list[dict]:
    events = nightly_wave2()
    events.append(
        {
            "type": "run_failed",
            "error_type": "BenchmarkMatrixError",
            "message": "matrix incomplete",
            "recorded": 12,
            "expected": 600,
            "csv_path": "o.csv",
            "log_path": "l.log",
        }
    )
    return events


def solverforge_only() -> list[dict]:
    solvers = [{"name": "solverforge", "version": "0.32.2"}]
    events = fresh_run()
    events[0]["solvers"] = solvers
    events[0]["expected_count"] = 6
    events.extend(
        [
            result(
                "X-n101-k11",
                "solverforge",
                budget=1,
                cost=27830,
                ratio=1.0087,
                wall=1.01,
            ),
            result(
                "X-n101-k11", "solverforge", budget=10, cost=26602, ratio=1.0, wall=9.99
            ),
            result(
                "X-n102-k12",
                "solverforge",
                budget=1,
                cost=27190,
                ratio=1.0138,
                wall=1.02,
            ),
            result(
                "X-n102-k12",
                "solverforge",
                budget=10,
                cost=26820,
                ratio=1.0029,
                wall=9.98,
            ),
        ]
    )
    events.append(
        completed(
            4,
            6,
            solver_versions={"solverforge": "0.32.2"},
            elapsed_seconds=34.0,
        )
    )
    return events


SCENARIOS = {
    "fresh-run": (fresh_run, ["0 solving", "CSV recording"]),
    "mid-run": (mid_run, ["● Running", "◆", "RECENT RESULTS"]),
    "near-complete": (near_complete, ["● Running"]),
    "late-solver": (late_solver, ["over budget"]),
    "outside-tolerance": (outside_tolerance, ["outside wall tolerance"]),
    "watchdog": (watchdog, ["Running"]),
    "solver-error": (solver_error, ["Running"]),
    "validation-failure": (validation_failure, ["Running"]),
    "completed-clean": (completed_clean, ["BENCHMARK COMPLETE"]),
    "completed-with-issues": (completed_with_issues, ["COMPLETE WITH ISSUES"]),
    "failed-run": (failed_run, ["BENCHMARK FAILED"]),
    "interrupted-run": (interrupted_run, ["BENCHMARK INTERRUPTED"]),
    "nightly-wave1": (nightly_wave1, ["HOSPITAL SCALE", "DELIVERY SCALE"]),
    "nightly-wave2": (nightly_wave2, ["NURSE ROSTERING", "JOB-SHOP"]),
    "nightly-partial-failure": (nightly_partial_failure, ["failed"]),
    "solverforge-only": (solverforge_only, ["QUALITY BY INSTANCE"]),
}

DASHBOARD_SCENARIOS = {
    "fresh-run",
    "mid-run",
    "near-complete",
    "late-solver",
    "outside-tolerance",
    "watchdog",
    "solver-error",
    "validation-failure",
    "nightly-wave1",
    "nightly-wave2",
    "nightly-partial-failure",
}


def render_console(width: int, height: int) -> Console:
    return Console(
        file=io.StringIO(),
        width=width,
        height=height,
        highlight=False,
        emoji=False,
        theme=build_theme(),
        no_color=True,
        force_terminal=False,
    )


def run(out_dir: Path, check: bool) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    from rich.cells import cell_len

    for name, (builder, markers) in SCENARIOS.items():
        state = _feed(builder())
        text_parts: list[str] = []
        for width in WIDTHS:
            console = render_console(width, 40)
            set_render_hints(width=width, height=40)
            if name in DASHBOARD_SCENARIOS:
                console.print(render_dashboard(state))
            else:
                for part in render_run_summary(state):
                    console.print(part)
            rendered = console.file.getvalue()  # type: ignore[attr-defined]
            text_parts.append(f"=== {name} @ {width}x40 ===\n{rendered}")
            overflowing = [
                line for line in rendered.splitlines() if cell_len(line) > width
            ]
            if overflowing:
                failures.append(
                    f"{name}@{width}: {len(overflowing)} line(s) exceed width, "
                    f"e.g. {overflowing[0][:80]!r}"
                )
        combined = "\n".join(text_parts)
        (out_dir / f"{name}.txt").write_text(combined, encoding="utf-8")
        if check:
            for marker in markers:
                if marker not in combined:
                    failures.append(f"{name}: missing marker {marker!r}")
        print(f"rendered {name}: {len(combined)} chars")
    if failures:
        for failure in failures:
            print(f"FAIL {failure}", file=sys.stderr)
        return 1
    if check:
        print(
            f"presentation fixtures verified: {len(SCENARIOS)} scenarios x {len(WIDTHS)} widths"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Render presentation fixtures.")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("build/presentation"))
    args = parser.parse_args()
    return run(args.out, args.check)


if __name__ == "__main__":
    sys.exit(main())
