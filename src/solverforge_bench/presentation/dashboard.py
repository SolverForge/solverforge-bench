"""Live dashboard rendering for the renderer process.

Pure rendering over :class:`RunState`. The renderer owns the refresh clock; the
benchmark process never renders. Elapsed attempt time is computed here from
monotonic timestamps published by the producer, so no solver is ever contacted
for progress and no producer work happens at refresh rate.
"""

from __future__ import annotations

import time

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from solverforge_bench.presentation import metrics
from solverforge_bench.presentation.formatting import (
    MISSING,
    format_clock,
    format_cost,
    format_duration,
    format_gap,
    format_percent,
    safe_text,
)
from solverforge_bench.presentation.state import (
    ActiveAttempt,
    RunState,
    SuiteState,
    current_comparison,
)
from solverforge_bench.presentation.summary import counts_for_dashboard, elapsed_now


def _bar(fraction: float, width: int, *, overflow: bool = False) -> Text:
    width = max(10, width)
    clamped = min(max(fraction, 0.0), 1.0)
    filled = int(round(clamped * (width - 1)))
    text = Text()
    style = "warning" if overflow else "brand.bright"
    text.append("━" * filled, style=style)
    text.append("╸", style=style)
    text.append("━" * max(0, width - 1 - filled), style="border")
    return text


def _solver_style(solver: str) -> str:
    if solver == "solverforge" or solver.startswith("solverforge-"):
        return "solverforge"
    return ""


def _header(state: RunState) -> RenderableType:
    left = Text()
    left.append("SolverForge Bench", style="brand")
    if len(state.suites) == 1:
        suite = next(iter(state.suites.values()))
        left.append("  /  ", style="muted")
        left.append(safe_text(suite.title), style="bold")
    elif state.suites:
        left.append("  /  ", style="muted")
        left.append(f"{len(state.suites)} suites", style="bold")
    right = Text()
    if state.suites:
        suite = next(iter(state.suites.values()))
        right.append(
            "NIGHTLY" if suite.nightly else suite.run_kind.upper(), style="heading"
        )
    grid = Table.grid(padding=(0, 2))
    grid.add_column(ratio=1)
    grid.add_column(justify="right")
    grid.add_row(left, right)
    return Group(grid, Rule(style="rule"))


def _overall(state: RunState) -> RenderableType:
    recorded = sum(s.recorded for s in state.suites.values())
    expected = sum(s.expected_count for s in state.suites.values())
    elapsed = max(
        (e for e in (elapsed_now(s) for s in state.suites.values()) if e is not None),
        default=None,
    )
    fraction = recorded / expected if expected else 0.0
    width = max(20, _target_width() - 40)
    text = Text()
    text.append(f"{recorded} / {expected} attempts", style="bold")
    if expected:
        text.append(f"  {format_percent(fraction)}", style="muted")
    if elapsed is not None:
        text.append(f"    elapsed {format_clock(elapsed)}", style="muted")
    return Group(_bar(fraction, width), text, Text())


_TARGET_WIDTH = 120


def _target_width() -> int:
    return _TARGET_WIDTH


def _active_attempt_panel(suite: SuiteState, width: int) -> RenderableType | None:
    attempt = suite.active_attempt
    if attempt is None:
        return None
    now = time.monotonic()
    elapsed = max(0.0, now - attempt.start_monotonic)
    budget = attempt.time_limit_seconds
    fraction = elapsed / budget if budget else 0.0
    tolerance_boundary = budget * suite.wall_time_tolerance
    overflow = elapsed > budget
    beyond_tolerance = elapsed > tolerance_boundary

    title = Text()
    title.append("● ", style="active")
    title.append(safe_text(attempt.solver), style=_solver_style(attempt.solver))
    if suite.cpus:
        title.append(f"    CPU {safe_text(suite.cpus)}", style="muted")

    body = Table.grid(padding=(0, 2))
    body.add_column()
    body.add_column(justify="right")
    size = suite.current_case.instance_size if suite.current_case else None
    identity = safe_text(attempt.instance)
    if size:
        identity += f"  ({safe_text(size)})"
    body.add_row(Text(identity, style="bold"), Text())
    body.add_row(
        _bar(fraction, width),
        Text(
            f"~{format_duration(elapsed)} / {format_duration(float(budget))}",
            style="number",
        ),
    )
    timing = Text(style="muted")
    if beyond_tolerance:
        timing.append("outside wall tolerance", style="warning")
        timing.append(f"    watchdog {format_duration(attempt.watchdog_seconds)}")
    elif overflow:
        timing.append(
            f"over budget by {format_duration(elapsed - budget)}", style="warning"
        )
        timing.append(
            f"    wall tolerance {format_duration(tolerance_boundary)} · "
            f"watchdog {format_duration(attempt.watchdog_seconds)}"
        )
    else:
        timing.append(
            f"wall tolerance {format_duration(tolerance_boundary)} · "
            f"watchdog {format_duration(attempt.watchdog_seconds)}"
        )
    return Panel(
        Group(body, Text(), timing),
        title=title,
        border_style="active" if not overflow else "warning",
        expand=True,
    )


def _comparison_table(suite: SuiteState) -> RenderableType | None:
    attempt = suite.active_attempt
    rows = current_comparison(suite)
    if attempt is None or not rows:
        return None
    budget = attempt.time_limit_seconds
    title = Text(
        f" CURRENT INSTANCE  ·  {safe_text(attempt.instance)}  ·  {budget}s ",
        style="heading",
    )
    table = Table(box=None, padding=(0, 2), header_style="table.header")
    table.add_column("Solver")
    table.add_column("Status")
    table.add_column("Cost", justify="right")
    table.add_column("Gap", justify="right")
    table.add_column("Wall", justify="right")
    table.add_column("Budget", justify="right")
    eligible_costs = [
        float(row["cost"])
        for row in rows
        if row.get("view") == "done" and metrics.is_eligible_score(row)
    ]
    best_cost = min(eligible_costs) if eligible_costs else None
    for row in rows:
        solver = str(row.get("solver"))
        view = row.get("view")
        solver_text = Text(safe_text(solver), style=_solver_style(solver))
        if view == "running":
            table.add_row(
                solver_text,
                Text("● Running", style="active"),
                Text(MISSING, style="muted"),
                Text(MISSING, style="muted"),
                Text(MISSING, style="muted"),
                Text(MISSING, style="muted"),
            )
        elif view == "pending":
            table.add_row(
                solver_text,
                Text("○ Pending", style="muted"),
                Text(MISSING, style="muted"),
                Text(MISSING, style="muted"),
                Text(MISSING, style="muted"),
                Text(MISSING, style="muted"),
            )
        else:
            outcome = metrics.classify_outcome(row)
            cost = row.get("cost")
            is_best = (
                metrics.is_eligible_score(row)
                and best_cost is not None
                and cost is not None
                and float(cost) == best_cost
            )
            status = metrics.OUTCOME_LABELS[outcome]
            if outcome == metrics.OUTCOME_FEASIBLE:
                glyph, status_style = "✓", "success"
            else:
                glyph, status_style = "✗", "failure"
            if is_best:
                status_text = Text(f"◆ {status}", style="best")
            else:
                status_text = Text(f"{glyph} {status}", style=status_style)
            wall = row.get("actual_time_seconds")
            budget_frac = float(wall) / budget if wall is not None and budget else None
            timing = metrics.classify_timing(row)
            if timing == metrics.TIMING_WATCHDOG:
                status_text = Text("✗ Watchdog", style="failure")
            elif timing == metrics.TIMING_OVER_BUDGET:
                status_text.append(" (over)", style="warning")
            elif timing == metrics.TIMING_LATE:
                status_text.append(" (late)", style="warning")
            table.add_row(
                solver_text,
                status_text,
                (
                    Text(format_cost(cost), style="best" if is_best else "number")
                    if cost is not None
                    else Text(MISSING, style="muted")
                ),
                (
                    Text(format_gap(row.get("quality_ratio")), style="number")
                    if row.get("quality_ratio") is not None
                    else Text(MISSING, style="muted")
                ),
                (
                    Text(format_duration(float(wall)), style="number")
                    if wall is not None
                    else Text(MISSING, style="muted")
                ),
                (
                    Text(format_percent(budget_frac), style="muted")
                    if budget_frac is not None
                    else Text(MISSING, style="muted")
                ),
            )
    note = Text()
    if best_cost is not None:
        note.append(f"Best cost {format_cost(best_cost)}", style="best")
    note.append("    lower is better · includes late rows", style="muted")
    return Group(title, table, note, Text())


def _recent_table(suite: SuiteState, limit: int) -> RenderableType | None:
    if limit <= 0 or not suite.results:
        return None
    best = metrics.recent_best(suite.results, limit=limit)
    if not best:
        return None
    title = Text(" RECENT RESULTS ", style="heading")
    table = Table(box=None, padding=(0, 2), header_style="table.header")
    table.add_column("Instance")
    table.add_column("Budget", justify="right")
    table.add_column("Best solver")
    table.add_column("Cost", justify="right")
    table.add_column("Gap", justify="right")
    table.add_column("Time", justify="right")
    for entry in best:
        solver = entry.get("best_solver")
        table.add_row(
            Text(safe_text(entry["instance"])),
            f"{entry['budget']}s",
            (
                Text(safe_text(str(solver)), style=_solver_style(str(solver)))
                if solver
                else Text(MISSING, style="muted")
            ),
            (
                Text(format_cost(entry["cost"]), style="best")
                if entry.get("cost") is not None and solver
                else Text(MISSING, style="muted")
            ),
            (
                Text(format_gap(entry.get("quality_ratio")), style="number")
                if entry.get("quality_ratio") is not None
                else Text(MISSING, style="muted")
            ),
            (
                Text(format_duration(entry.get("actual")), style="number")
                if entry.get("actual") is not None
                else Text(MISSING, style="muted")
            ),
        )
    return Group(title, table, Text())


def _suite_card(suite: SuiteState, width: int) -> RenderableType:
    counts = counts_for_dashboard(suite)
    body: list[RenderableType] = []
    if suite.active_attempt is not None:
        attempt: ActiveAttempt = suite.active_attempt
        elapsed = max(0.0, time.monotonic() - attempt.start_monotonic)
        line = Text()
        line.append("● ", style="active")
        line.append(safe_text(attempt.solver), style=_solver_style(attempt.solver))
        line.append(f"  {safe_text(attempt.instance)}", style="bold")
        body.append(line)
        body.append(
            Group(
                _bar(
                    (
                        elapsed / attempt.time_limit_seconds
                        if attempt.time_limit_seconds
                        else 0.0
                    ),
                    max(20, width - 16),
                ),
            )
        )
        body.append(
            Text(
                f"~{format_duration(elapsed)} / "
                f"{format_duration(float(attempt.time_limit_seconds))}  ·  "
                f"case {suite.completed_cases}/{len(suite.cases)}",
                style="muted",
            )
        )
    else:
        body.append(Text("waiting for solver activity…", style="muted"))
    counters = Text(style="muted")
    counters.append(f"feasible {counts['feasible']}")
    if counts["no_solution"]:
        counters.append(f"  ·  no solution {counts['no_solution']}", style="warning")
    if counts["errors"]:
        counters.append(f"  ·  errors {counts['errors']}", style="failure")
    if counts["late"]:
        counters.append(f"  ·  late {counts['late']}", style="warning")
    body.append(counters)
    title = Text()
    title.append(safe_text(suite.title.upper()), style="heading")
    title.append(
        f"  ·  CPU {safe_text(suite.cpus) if suite.cpus else MISSING}", style="muted"
    )
    status = suite.status
    if status == "failed":
        title.append("  ·  failed", style="failure")
    elif status == "completed":
        title.append("  ·  complete", style="success")
    elif status == "interrupted":
        title.append("  ·  interrupted", style="warning")
    return Panel(
        Group(*body),
        title=title,
        subtitle=Text(f"{counts['recorded']}/{counts['expected']}", style="muted"),
        border_style="failure" if status == "failed" else "active",
        expand=True,
    )


def _footer(state: RunState) -> RenderableType:
    text = Text(style="muted")
    text.append(f"{len(state.suites)} suite{'s' if len(state.suites) != 1 else ''}")
    active = sum(1 for s in state.suites.values() if s.active_attempt is not None)
    text.append(f"  ·  {active} solving")
    csv = next((s.csv_path for s in state.suites.values() if s.csv_path), None)
    if csv:
        text.append("  ·  CSV recording")
    text.append("  ·  Ctrl+C to stop")
    return text


def render_dashboard(state: RunState) -> RenderableType:
    """Render one dashboard frame for the current run state."""

    parts: list[RenderableType] = [_header(state)]
    if not state.suites:
        parts.append(
            Text("waiting for the benchmark to plan its matrix…", style="muted")
        )
        return Group(*parts)
    width = _target_width()
    parts.append(_overall(state))
    parts.append(Text())
    if len(state.suites) == 1:
        suite = next(iter(state.suites.values()))
        if suite.lock_waiting:
            parts.append(Text("waiting for the benchmark lock…", style="warning"))
        active = _active_attempt_panel(suite, max(30, width - 20))
        if active:
            parts.append(active)
        comparison = _comparison_table(suite)
        if comparison:
            parts.append(comparison)
        height_hint = _recent_limit()
        recent = _recent_table(suite, height_hint)
        if recent:
            parts.append(recent)
    else:
        for suite in state.suites.values():
            parts.append(_suite_card(suite, max(30, width - 8)))
    parts.append(Rule(style="rule"))
    parts.append(_footer(state))
    return Group(*parts)


_RECENT_LIMIT = 5


def _recent_limit() -> int:
    return _RECENT_LIMIT


def set_render_hints(*, width: int, height: int) -> None:
    """Apply terminal dimensions; recent-history shrinks with height."""

    global _TARGET_WIDTH, _RECENT_LIMIT
    _TARGET_WIDTH = max(40, width)
    if height >= 40:
        _RECENT_LIMIT = 5
    elif height >= 30:
        _RECENT_LIMIT = 3
    elif height >= 22:
        _RECENT_LIMIT = 1
    else:
        _RECENT_LIMIT = 0


def render_waiting(producer_pid: int | None) -> RenderableType:
    text = Text()
    text.append("SolverForge Bench", style="brand")
    text.append("  ·  waiting for benchmark events", style="muted")
    if producer_pid:
        text.append(f"  (producer pid {producer_pid})", style="muted")
    return text
