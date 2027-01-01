"""Append-only plain reporter: the no-animation presentation surface.

Safe on dumb terminals, under ``NO_COLOR``, and beside raw solver output. It
prints on events only — no background thread, no cursor control, no polling.
"""

from __future__ import annotations

import sys
from typing import Any

from rich.console import Console

from solverforge_bench.presentation import metrics
from solverforge_bench.presentation.formatting import (
    format_cost,
    format_duration,
    format_gap,
    safe_text,
)
from solverforge_bench.presentation.state import RunState
from solverforge_bench.presentation.summary import render_run_summary
from solverforge_bench.presentation.theme import build_theme

_OUTCOME_STYLES = {
    metrics.OUTCOME_FEASIBLE: "green",
    metrics.OUTCOME_NO_SOLUTION: "yellow",
    metrics.OUTCOME_NO_INCUMBENT: "yellow",
    metrics.OUTCOME_PROVED_INFEASIBLE: "yellow",
    metrics.OUTCOME_INFEASIBLE: "red",
    metrics.OUTCOME_WATCHDOG: "red",
    metrics.OUTCOME_ADAPTER_ERROR: "red",
    metrics.OUTCOME_MODEL_INVALID: "red",
    metrics.OUTCOME_INVALID_SOLUTION: "red",
    metrics.OUTCOME_INVALID_START: "red",
    metrics.OUTCOME_UNKNOWN: "magenta",
}


class PlainReporter:
    """Event consumer that prints append-only lines and a final summary."""

    def __init__(self, *, console: Console | None = None) -> None:
        self._console = console or Console(
            file=sys.stdout,
            highlight=False,
            emoji=False,
            theme=build_theme(),
        )
        self._state = RunState()
        self._closed = False
        self._planned_benchmark: str | None = None

    def send(self, event: dict[str, Any]) -> None:
        if self._closed:
            return
        self._state.apply(event)
        kind = event.get("type")
        handler = getattr(self, f"_print_{kind}", None)
        if handler is not None:
            handler(event)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        parts = render_run_summary(self._state)
        self._console.print()
        for part in parts:
            self._console.print(part)

    # -- printers ---------------------------------------------------------

    def _print_run_planned(self, event: dict[str, Any]) -> None:
        self._planned_benchmark = str(event.get("benchmark"))
        solvers = ", ".join(str(s.get("name")) for s in event.get("solvers", []))
        expected = event.get("expected_count")
        self._console.print()
        self._console.print(
            f"[bold #10B981]SolverForge Bench[/] / {safe_text(event.get('title'))}"
            f"  ·  {solvers}  ·  {expected} attempts"
        )

    def _print_lock_waiting(self, event: dict[str, Any]) -> None:
        self._console.print("[muted]waiting for the benchmark lock…[/]")

    def _print_case_started(self, event: dict[str, Any]) -> None:
        index = event.get("index")
        total = event.get("total")
        size = event.get("instance_size")
        suffix = f" ({safe_text(size)})" if size else ""
        self._console.print(
            f"\n[bold]→ {safe_text(event.get('instance'))}[/]{suffix}"
            f"  [muted]{int(index) + 1 if isinstance(index, int) else index}/{total}[/]"
        )

    def _print_attempt_started(self, event: dict[str, Any]) -> None:
        self._console.print(
            "  [blue]●[/] "
            f"{safe_text(event.get('solver'))} "
            f"[muted]budget {event.get('time_limit_seconds')}s[/]"
        )

    def _print_attempt_finished(self, event: dict[str, Any]) -> None:
        outcome = metrics.classify_outcome(event)
        timing_note = ""
        timing = metrics.classify_timing(event)
        if timing == metrics.TIMING_WATCHDOG:
            timing_note = " [red](watchdog)[/]"
        elif timing == metrics.TIMING_OVER_BUDGET:
            timing_note = " [yellow](over budget)[/]"
        elif timing == metrics.TIMING_LATE:
            timing_note = " [yellow](late)[/]"
        if outcome == metrics.OUTCOME_FEASIBLE:
            self._console.print(
                f"  [green]✓[/] {safe_text(event.get('solver'))}  "
                f"{format_cost(event.get('cost'))}  "
                f"{format_gap(event.get('quality_ratio'))}  "
                f"{format_duration(event.get('actual_time_seconds'))}"
                f"{timing_note}"
            )
        else:
            label = metrics.OUTCOME_LABELS[outcome]
            self._console.print(
                f"  [{_OUTCOME_STYLES[outcome]}]✗[/] "
                f"{safe_text(event.get('solver'))}  {label}  {format_duration(event.get('actual_time_seconds'))}{timing_note}"
            )

    def _print_run_completed(self, event: dict[str, Any]) -> None:
        recorded = event.get("recorded")
        expected = event.get("expected")
        if recorded != expected:
            self._console.print(
                f"[red]matrix incomplete: {recorded}/{expected} recorded[/]"
            )

    def _print_run_failed(self, event: dict[str, Any]) -> None:
        self._console.print(
            f"[bold red]✗ benchmark failed:[/] "
            f"{safe_text(event.get('error_type'))}: "
            f"{safe_text(event.get('message'))}"
        )

    def _print_run_interrupted(self, event: dict[str, Any]) -> None:
        recorded = event.get("recorded")
        expected = event.get("expected")
        self._console.print(
            f"[yellow]▲ interrupted after {recorded}/{expected} attempts[/]"
        )
