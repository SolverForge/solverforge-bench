#!/usr/bin/env python3.14
"""Summary and plain-reporter tests using synthetic fixture events."""

from __future__ import annotations

import io
import unittest

from rich.console import Console

from solverforge_bench.presentation.plain import PlainReporter
from solverforge_bench.presentation.state import RunState
from solverforge_bench.presentation.summary import render_run_summary
from solverforge_bench.presentation.suites import (
    is_catalog_suite,
    presentation_for,
)
from solverforge_bench.presentation.theme import build_theme


def row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "type": "attempt_finished",
        "benchmark": "cvrp",
        "dataset": "X",
        "dataset_set": "canonical",
        "instance": "X-n101-k25",
        "solver": "solverforge",
        "time_limit_seconds": 10,
        "termination_status": "solution_returned",
        "run_error": None,
        "hard_feasible": True,
        "cost": 27591,
        "quality_ratio": 1.0,
        "actual_time_seconds": 9.99,
        "wall_time_over_limit": False,
        "watchdog_killed": False,
        "fair_start_valid": True,
        "validation_error": None,
        "reference_kind": "known_optimum",
    }
    base.update(overrides)
    return base


def planned(**overrides: object) -> dict[str, object]:
    event: dict[str, object] = {
        "type": "run_planned",
        "benchmark": "cvrp",
        "title": "Capacitated Vehicle Routing",
        "category": "list_variable",
        "solvers": [
            {"name": "solverforge", "version": "0.32.2"},
            {"name": "pyvrp", "version": "0.14.1"},
        ],
        "time_limits": [1, 10],
        "expected_count": 8,
        "matrix_sha256": "abc",
        "run_kind": "quick",
        "nightly": False,
        "output_path": "/repo/list-variable/cvrp/data/out.csv",
        "log_path": "/repo/logs/run.log",
        "solver_log_dir": "/repo/logs/solvers",
        "cpus": "0",
        "cases": [
            {
                "instance": "X-n101-k25",
                "dataset": "X",
                "dataset_set": "c",
                "instance_size": "101 customers",
                "index": 0,
            },
        ],
    }
    event.update(overrides)
    return event


def feed(events: list[dict[str, object]]) -> RunState:
    state = RunState()
    for event in events:
        state.apply(event)
    return state


class SuiteRegistryTests(unittest.TestCase):
    def test_registry_covers_all_five_suites(self) -> None:
        for name in (
            "cvrp",
            "employee-scheduling",
            "job-shop-scheduling",
            "hospital-scale",
            "delivery-scale",
        ):
            self.assertIsNot(presentation_for(name), presentation_for("unknown"))

    def test_huge_scale_has_no_reference(self) -> None:
        for name in ("hospital-scale", "delivery-scale"):
            self.assertFalse(presentation_for(name).has_reference)
            self.assertFalse(is_catalog_suite(name))


class SummaryRenderingTests(unittest.TestCase):
    def _console(self) -> Console:
        return Console(
            file=io.StringIO(),
            width=100,
            highlight=False,
            force_terminal=False,
            theme=build_theme(),
        )

    def test_completed_catalog_summary_contains_expected_sections(self) -> None:
        state = feed(
            [
                planned(),
                row(cost=100, quality_ratio=1.0, time_limit_seconds=1),
                row(solver="pyvrp", cost=110, quality_ratio=1.1, time_limit_seconds=1),
                row(instance="b", cost=100, quality_ratio=1.0, time_limit_seconds=1),
                row(
                    instance="b",
                    solver="pyvrp",
                    cost=105,
                    quality_ratio=1.05,
                    time_limit_seconds=1,
                ),
                row(cost=100, quality_ratio=1.0, time_limit_seconds=10, instance="c"),
                row(
                    instance="c",
                    solver="pyvrp",
                    cost=120,
                    quality_ratio=1.2,
                    time_limit_seconds=10,
                ),
                row(
                    instance="d",
                    time_limit_seconds=10,
                    solver="pyvrp",
                    termination_status="no_solution",
                    hard_feasible=False,
                    cost=None,
                    quality_ratio=None,
                    run_error="NoSolutionFoundError",
                ),
                {
                    "type": "run_completed",
                    "recorded": 6,
                    "expected": 8,
                    "elapsed_seconds": 120.0,
                    "csv_path": "/repo/out.csv",
                    "log_path": "/repo/run.log",
                    "solver_log_dir": "/repo/logs",
                    "postgres_run_id": "abc-123",
                    "solver_versions": {"solverforge": "0.32.2"},
                },
            ]
        )
        parts = render_run_summary(state)
        console = self._console()
        for part in parts:
            console.print(part)
        text = console.file.getvalue()  # type: ignore[attr-defined]
        self.assertIn("BENCHMARK INCOMPLETE", text)
        self.assertIn("SOLVERFORGE HEAD-TO-HEAD", text)
        self.assertIn("ATTENTION", text)
        self.assertIn("6 / 8 attempts", text)

    def test_solverforge_only_summary_skips_leaderboard(self) -> None:
        state = feed(
            [
                planned(solvers=[{"name": "solverforge", "version": "0.32.2"}]),
                row(cost=100, quality_ratio=1.0),
                {
                    "type": "run_completed",
                    "recorded": 1,
                    "expected": 1,
                    "elapsed_seconds": 5.0,
                    "csv_path": "/repo/out.csv",
                    "log_path": "/repo/run.log",
                    "solver_log_dir": "",
                    "postgres_run_id": None,
                    "solver_versions": {"solverforge": "0.32.2"},
                },
            ]
        )
        parts = render_run_summary(state)
        console = self._console()
        for part in parts:
            console.print(part)
        text = console.file.getvalue()  # type: ignore[attr-defined]
        self.assertIn("QUALITY BY INSTANCE", text)
        self.assertNotIn("HEAD-TO-HEAD", text)

    def test_failure_summary_shows_error_and_counts(self) -> None:
        state = feed(
            [
                planned(),
                row(),
                {
                    "type": "run_failed",
                    "error_type": "OSError",
                    "message": "csv write failed",
                    "recorded": 1,
                    "expected": 8,
                    "csv_path": None,
                    "log_path": None,
                },
            ]
        )
        parts = render_run_summary(state)
        console = self._console()
        for part in parts:
            console.print(part)
        text = console.file.getvalue()  # type: ignore[attr-defined]
        self.assertIn("BENCHMARK FAILED", text)
        self.assertIn("csv write failed", text)

    def test_issue_summary_is_warning_not_success(self) -> None:
        state = feed(
            [
                planned(),
                row(
                    termination_status="no_solution",
                    hard_feasible=False,
                    cost=None,
                    quality_ratio=None,
                    run_error="NoSolutionFoundError",
                    solver="optimaru",
                ),
                {
                    "type": "run_completed",
                    "recorded": 1,
                    "expected": 1,
                    "elapsed_seconds": 30.0,
                    "csv_path": "/o.csv",
                    "log_path": "/r.log",
                    "solver_log_dir": "",
                    "postgres_run_id": None,
                    "solver_versions": {},
                },
            ]
        )
        parts = render_run_summary(state)
        console = self._console()
        for part in parts:
            console.print(part)
        text = console.file.getvalue()  # type: ignore[attr-defined]
        self.assertIn("COMPLETE WITH ISSUES", text)
        self.assertIn("No solution", text)

    def test_no_data_summary(self) -> None:
        parts = render_run_summary(RunState())
        console = self._console()
        for part in parts:
            console.print(part)
        self.assertIn("No benchmark data", console.file.getvalue())  # type: ignore[attr-defined]


class PlainReporterTests(unittest.TestCase):
    def _reporter(self) -> tuple[PlainReporter, str]:
        buffer = io.StringIO()
        console = Console(file=buffer, width=100, highlight=False, theme=build_theme())
        return PlainReporter(console=console), buffer

    def test_plain_flow_renders_progress_and_summary(self) -> None:
        reporter, buffer = self._reporter()
        reporter.send(planned())
        reporter.send(
            {
                "type": "case_started",
                "index": 1,
                "total": 1,
                "dataset": "X",
                "dataset_set": "c",
                "instance": "X-n101-k25",
                "instance_size": None,
            }
        )
        reporter.send(
            {
                "type": "attempt_started",
                "instance": "X-n101-k25",
                "solver": "solverforge",
                "time_limit_seconds": 10,
                "watchdog_seconds": 15.0,
                "start_monotonic": 1.0,
            }
        )
        reporter.send(row())
        reporter.send(
            {
                "type": "run_completed",
                "recorded": 1,
                "expected": 8,
                "elapsed_seconds": 4.0,
                "csv_path": "/o.csv",
                "log_path": "/r.log",
                "solver_log_dir": "",
                "postgres_run_id": None,
                "solver_versions": {},
            }
        )
        reporter.close()
        text = buffer.getvalue()
        self.assertIn("→ X-n101-k25", text)
        self.assertIn("27,591", text)
        self.assertIn("BENCHMARK INCOMPLETE", text)

    def test_send_after_close_is_ignored(self) -> None:
        reporter, buffer = self._reporter()
        reporter.close()
        reporter.send(planned())
        self.assertNotIn("CVRP", buffer.getvalue())

    def test_failure_line_printed(self) -> None:
        reporter, buffer = self._reporter()
        reporter.send(planned())
        reporter.send(
            {
                "type": "run_failed",
                "error_type": "OSError",
                "message": "boom",
                "recorded": 0,
                "expected": 8,
                "csv_path": None,
                "log_path": None,
            }
        )
        reporter.close()
        self.assertIn("boom", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
