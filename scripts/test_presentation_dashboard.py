#!/usr/bin/env python3.14
"""Transport, dashboard and renderer lifecycle tests (fixture-driven only)."""

from __future__ import annotations

import io
import json
import unittest
from pathlib import Path

from rich.console import Console

from solverforge_bench.presentation import dashboard, transport
from solverforge_bench.presentation.console import (
    DisplaySession,
    renderer_argv,
    resolve_session_mode,
)
from solverforge_bench.presentation.dashboard import render_dashboard
from solverforge_bench.presentation.state import RunState
from solverforge_bench.presentation.theme import build_theme
from solverforge_bench.presentation.transport import (
    EventPublisher,
    JournalReader,
    create_journal,
)


def planned_event(benchmark: str = "cvrp") -> dict[str, object]:
    return {
        "type": "run_planned",
        "benchmark": benchmark,
        "title": "Capacitated Vehicle Routing",
        "category": "list_variable",
        "solvers": [
            {"name": "solverforge", "version": "0.32.2"},
            {"name": "pyvrp", "version": "0.14.1"},
        ],
        "time_limits": [10],
        "expected_count": 4,
        "matrix_sha256": "abc",
        "run_kind": "quick",
        "nightly": False,
        "output_path": "/repo/out.csv",
        "log_path": "/repo/run.log",
        "solver_log_dir": "/repo/logs",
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


def _console(width: int = 120, height: int = 40) -> Console:
    return Console(
        file=io.StringIO(),
        width=width,
        height=height,
        highlight=False,
        theme=build_theme(),
    )


class TransportTests(unittest.TestCase):
    def test_journal_round_trip_preserves_events(self) -> None:
        journal = create_journal()
        try:
            publisher = EventPublisher(journal, benchmark="cvrp")
            publisher.send(planned_event())
            publisher.send({"type": "attempt_started", "instance": "a"})
            publisher.close(status=0, machine_lines=["/repo/out.csv"])
            reader = JournalReader(journal.path)
            events = reader.read_all()
            self.assertEqual(events[0]["type"], "journal_header")
            self.assertEqual(events[1]["type"], "run_planned")
            self.assertEqual(events[-1]["type"], "producer_exit")
            self.assertEqual(events[-1]["machine_lines"], ["/repo/out.csv"])
            self.assertFalse(reader.parse_errors)
            # Sequence numbers let a renderer detect lost lines.
            seqs = [event["seq"] for event in events if "seq" in event]
            self.assertEqual(seqs, sorted(seqs))
        finally:
            transport.cleanup_journal(journal)
        self.assertFalse(journal.directory.exists())

    def test_multi_producer_journal_reads_all_writers(self) -> None:
        journal = create_journal()
        try:
            first = EventPublisher(journal, benchmark="cvrp")
            first.send(planned_event("cvrp"))
            second = EventPublisher(journal, benchmark="employee-scheduling")
            second.send(planned_event("employee-scheduling"))
            first.close(status=0, machine_lines=[])
            second.close(status=0, machine_lines=[])
            events = JournalReader(journal.path).read_all()
            benchmarks = {
                event["benchmark"] for event in events if event["type"] == "run_planned"
            }
            self.assertEqual(benchmarks, {"cvrp", "employee-scheduling"})
        finally:
            transport.cleanup_journal(journal)

    def test_missing_journal_reads_empty(self) -> None:
        reader = JournalReader(Path("/nonexistent/events.jsonl"))
        self.assertEqual(reader.poll(), [])


class DisplaySessionTests(unittest.TestCase):
    def test_live_with_journal_uses_publisher(self) -> None:
        journal = create_journal()
        try:
            session = DisplaySession("live", benchmark="cvrp", journal=journal)
            self.assertTrue(session.renders)
            session.send(planned_event())
            events = JournalReader(journal.path).read_all()
            self.assertEqual(events[-1]["type"], "run_planned")
            session.close(status=0, machine_lines=["x"])
            self.assertFalse(session.renders)
        finally:
            transport.cleanup_journal(journal)

    def test_live_without_journal_degrades_to_plain(self) -> None:
        session = DisplaySession("live", benchmark="cvrp", journal=None)
        self.assertFalse(session.renders)
        self.assertIsNone(session.publisher)
        self.assertIsNotNone(session.reporter)

    def test_plain_uses_reporter(self) -> None:
        session = DisplaySession("plain", benchmark="cvrp", journal=None)
        self.assertFalse(session.renders)
        self.assertIsNotNone(session.reporter)


class ResolveSessionModeTests(unittest.TestCase):
    def test_tty_resolves_live(self) -> None:
        tty_stream = io.StringIO()
        tty_stream.isatty = lambda: True  # type: ignore[method-assign]
        self.assertEqual(
            resolve_session_mode(
                None,
                {"TERM": "xterm-256color"},
                stdout=tty_stream,
                stderr=tty_stream,
            ),
            "live",
        )

    def test_env_display_beats_none(self) -> None:
        self.assertEqual(
            resolve_session_mode(None, {"BENCH_DISPLAY": "plain"}, stdout=None),
            "plain",
        )

    def test_explicit_arg_beats_env(self) -> None:
        self.assertEqual(
            resolve_session_mode("quiet", {"BENCH_DISPLAY": "plain"}, stdout=None),
            "quiet",
        )


class RendererArgvTests(unittest.TestCase):
    def test_renderer_argv_targets_module(self) -> None:
        from solverforge_bench.presentation.transport import cleanup_journal

        journal = create_journal()
        self.addCleanup(cleanup_journal, journal)
        argv = renderer_argv(journal, producer_pid=42)
        self.assertIn("-m", argv)
        self.assertIn("solverforge_bench.presentation", argv)
        self.assertIn("42", argv)


class DashboardTests(unittest.TestCase):
    def _state(self) -> RunState:
        state = RunState()
        state.apply(planned_event())
        state.apply(
            {
                "type": "case_started",
                "index": 0,
                "total": 2,
                "dataset": "X",
                "dataset_set": "c",
                "instance": "X-n101-k25",
                "instance_size": "101 customers",
            }
        )
        state.apply(
            {
                "type": "attempt_started",
                "instance": "X-n101-k25",
                "solver": "solverforge",
                "time_limit_seconds": 10,
                "watchdog_seconds": 15.0,
                "start_monotonic": 1.0,
            }
        )
        state.apply(
            {
                "type": "attempt_finished",
                "benchmark": "cvrp",
                "instance": "X-n101-k25",
                "solver": "pyvrp",
                "time_limit_seconds": 10,
                "termination_status": "solution_returned",
                "hard_feasible": True,
                "cost": 27000,
                "quality_ratio": 0.99,
                "actual_time_seconds": 9.99,
                "wall_time_over_limit": False,
                "watchdog_killed": False,
                "fair_start_valid": True,
                "validation_error": None,
            }
        )
        return state

    def _render(self, state: RunState, width: int, height: int) -> str:
        dashboard.set_render_hints(width=width, height=height)
        console = _console(width=width, height=height)
        console.print(render_dashboard(state))
        return console.file.getvalue()  # type: ignore[attr-defined]

    def test_frame_contains_active_solver_and_comparison(self) -> None:
        text = self._render(self._state(), 120, 40)
        self.assertIn("SolverForge Bench", text)
        self.assertIn("X-n101-k25", text)
        self.assertIn("Running", text)
        self.assertIn("27,000", text)
        self.assertIn("RECENT RESULTS", text)

    def test_empty_state_renders_waiting(self) -> None:
        text = self._render(RunState(), 120, 40)
        self.assertIn("waiting", text)

    def test_narrow_terminal_stays_within_width(self) -> None:
        from rich.cells import cell_len

        state = self._state()
        for width in (160, 120, 100, 80, 60):
            text = self._render(state, width, 24)
            overflowing = [line for line in text.splitlines() if cell_len(line) > width]
            self.assertEqual(
                overflowing,
                [],
                f"lines exceed {width} columns: {overflowing[:3]}",
            )

    def test_no_color_environment_produces_plain_output(self) -> None:
        console = Console(
            file=io.StringIO(),
            width=100,
            highlight=False,
            theme=build_theme(),
            no_color=True,
        )
        console.print(render_dashboard(self._state()))
        text = console.file.getvalue()  # type: ignore[attr-defined]
        self.assertNotIn("\x1b[", text)


class MachineLineEncodingTests(unittest.TestCase):
    def test_journal_lines_are_valid_json(self) -> None:
        journal = create_journal()
        try:
            publisher = EventPublisher(journal, benchmark="cvrp")
            publisher.send(planned_event())
            publisher.close(status=0, machine_lines=["a", "b"])
            raw = journal.path.read_text(encoding="utf-8").splitlines()
            for line in raw:
                json.loads(line)
        finally:
            transport.cleanup_journal(journal)


if __name__ == "__main__":
    unittest.main()
