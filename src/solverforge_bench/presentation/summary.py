"""Permanent report renderables for completed, failed and interrupted runs.

Every number comes from the reconciled run state at full precision. These are
descriptive reports: they do not implement credit policy or declare final
rankings beyond what the recorded rows substantiate.
"""

from __future__ import annotations

from typing import Any

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import time

from solverforge_bench.presentation import metrics
from solverforge_bench.presentation import suites as suite_registry
from solverforge_bench.presentation.formatting import (
    MISSING,
    format_clock,
    format_cost,
    format_gap,
    safe_text,
)
from solverforge_bench.presentation.state import RunState, SuiteState


def _solver_style(solver: str) -> str:
    if solver == "solverforge" or solver.startswith("solverforge-"):
        return "solverforge"
    return ""


def _header(state: SuiteState) -> RenderableType:
    left = Text()
    left.append("SolverForge Bench", style="brand")
    left.append("  /  ", style="muted")
    left.append(safe_text(state.title), style="bold")
    kind = "NIGHTLY" if state.nightly else state.run_kind.upper()
    right = Text(kind, style="heading")
    table = Table.grid(padding=(0, 2))
    table.add_column(justify="left", ratio=1)
    table.add_column(justify="right")
    table.add_row(left, right)
    return Group(table, Rule(style="rule"))


def _status_banner(state: SuiteState, incomplete_stream: bool) -> RenderableType:
    issues = (
        len(state.results)
        - state.outcome_counts.get(metrics.OUTCOME_FEASIBLE, 0)
        + state.late_count
    )
    if state.status == "failed":
        icon, style, label = "✗", "failure", "BENCHMARK FAILED"
        duration: str | None = None
    elif state.status == "interrupted":
        icon, style, label = "▲", "warning", "BENCHMARK INTERRUPTED"
        duration = None
    elif (
        incomplete_stream
        or state.status != "completed"
        or not state.expected_count
        or state.recorded != state.expected_count
        or len(state.result_by_key) != state.recorded
        or len(state.results) != state.recorded
    ):
        icon, style, label = "▲", "warning", "BENCHMARK INCOMPLETE"
        duration = state.elapsed_seconds
    elif issues:
        icon, style, label = "▲", "warning", "BENCHMARK COMPLETE WITH ISSUES"
        duration = state.elapsed_seconds
    else:
        icon, style, label = "✓", "success", "BENCHMARK COMPLETE"
        duration = state.elapsed_seconds
    line = Text()
    line.append(f"{icon} {label}", style=style)
    if duration is not None:
        line.append(f"    {format_clock(duration)}", style="muted")
    return Group(line, Text())


def _counts_line(state: SuiteState) -> RenderableType:
    counts = state.outcome_counts
    recorded = state.recorded
    expected = state.expected_count
    text = Text()
    text.append(
        f"{len(state.cases)} instance{'s' if len(state.cases) != 1 else ''}",
        style="bold",
    )
    text.append("  ·  ", style="muted")
    text.append(
        f"{len(state.solver_names)} solver{'s' if len(state.solver_names) != 1 else ''}",
        style="bold",
    )
    text.append("  ·  ", style="muted")
    text.append(f"{recorded} / {expected} attempts", style="bold")
    text.append("  ·  ", style="muted")
    text.append(f"{counts.get(metrics.OUTCOME_FEASIBLE, 0)} feasible", style="success")
    failures = len(state.results) - counts.get(metrics.OUTCOME_FEASIBLE, 0)
    if failures:
        text.append("  ·  ", style="muted")
        text.append(f"{failures} failed outcomes", style="failure")
    if state.late_count:
        text.append("  ·  ", style="muted")
        text.append(f"{state.late_count} outside wall tolerance", style="warning")
    return Group(text, Text())


def _is_solverforge_only(state: SuiteState) -> bool:
    return bool(state.solver_names) and all(
        name.startswith("solverforge") for name in state.solver_names
    )


def _budget_table(state: SuiteState, budget: int) -> RenderableType:
    if budget % 60 == 0 and budget >= 60:
        title = Text(f" {budget // 60} MINUTE BUDGET ".upper(), style="heading")
    else:
        title = Text(f" {budget} SECOND BUDGET ".upper(), style="heading")
    if not suite_registry.is_catalog_suite(state.benchmark):
        return _eligible_score_table(state, budget, title)
    table = Table(
        box=None,
        padding=(0, 2),
        header_style="table.header",
        title_justify="left",
    )
    table.add_column("Solver", style=None)
    table.add_column("Feasible", justify="right")
    table.add_column("Best", justify="right")
    table.add_column("Tied", justify="right")
    table.add_column("Median gap", justify="right")
    table.add_column("Late", justify="right")
    table.add_column("Errors", justify="right")
    stats = metrics.budget_stats(state.results, budget, state.solver_names)
    ranked = sorted(
        stats.values(),
        key=lambda s: (
            -(s.best + s.tied),
            s.median_quality_ratio if s.median_quality_ratio is not None else 9e9,
            s.solver,
        ),
    )
    for entry in ranked:
        solver_text = Text(safe_text(entry.solver), style=_solver_style(entry.solver))
        best_text = Text()
        if entry.best:
            best_text.append(f"◆ {entry.best}", style="best")
        else:
            best_text.append("0", style="muted")
        gap = entry.median_quality_ratio
        table.add_row(
            solver_text,
            f"{entry.feasible}/{entry.completed}",
            best_text,
            str(entry.tied) if entry.tied else Text("0", style="muted"),
            Text(format_gap(gap), style="number" if gap is not None else "muted"),
            Text(str(entry.late), style="warning" if entry.late else "muted"),
            Text(str(entry.errors), style="failure" if entry.errors else "muted"),
        )
    note = Text(
        "Provisional · lower gap is better · recorded rows only, pending "
        "attempts never count as losses",
        style="muted",
    )
    return Group(title, table, note, Text())


def _eligible_score_table(
    state: SuiteState, budget: int, title: Text
) -> RenderableType:
    """Huge-scale comparison: validated costs only, no reference value."""

    table = Table(
        box=None,
        padding=(0, 2),
        header_style="table.header",
        title_justify="left",
    )
    table.add_column("Solver")
    table.add_column("Feasible", justify="right")
    table.add_column("Median cost", justify="right")
    table.add_column("Best cost", justify="right")
    table.add_column("Late", justify="right")
    table.add_column("Errors", justify="right")
    stats = metrics.budget_stats(state.results, budget, state.solver_names)
    ranked = sorted(
        stats.values(),
        key=lambda s: (s.median_cost if s.median_cost is not None else 9e9, s.solver),
    )
    best_overall: float | None = None
    for entry in ranked:
        if entry.costs:
            candidate = entry.median_cost
            best_overall = (
                candidate if best_overall is None else min(best_overall, candidate)
            )
    for entry in ranked:
        solver_text = Text(safe_text(entry.solver), style=_solver_style(entry.solver))
        is_best = (
            entry.costs
            and best_overall is not None
            and entry.median_cost == best_overall
        )
        median_text = (
            Text(
                ("◆ " if is_best else "") + format_cost(entry.median_cost),
                style="best" if is_best else "number",
            )
            if entry.median_cost is not None
            else Text(MISSING, style="muted")
        )
        table.add_row(
            solver_text,
            f"{entry.feasible}/{entry.completed}",
            median_text,
            (
                format_cost(min(entry.costs))
                if entry.costs
                else Text(MISSING, style="muted")
            ),
            Text(str(entry.late), style="warning" if entry.late else "muted"),
            Text(str(entry.errors), style="failure" if entry.errors else "muted"),
        )
    note = Text(
        "Synthetic corpus: no official reference value exists; eligible "
        "validated costs only",
        style="muted",
    )
    return Group(title, table, note, Text())


def _solverforge_only_table(state: SuiteState) -> RenderableType | None:
    """Quality progression across budgets when only SolverForge variants run.

    Every variant gets its own column so `solverforge`, `solverforge-py` and
    thread-study variants stay separate. Huge-scale runs keep their eligible
    score tables instead — they carry no reference value to compute gaps from.
    """

    if not _is_solverforge_only(state):
        return None
    if not suite_registry.is_catalog_suite(state.benchmark):
        return None
    title = Text(" QUALITY BY INSTANCE ", style="heading")
    table = Table(
        box=None,
        padding=(0, 2),
        header_style="table.header",
        title_justify="left",
    )
    table.add_column("Instance")
    columns = [
        (solver, budget)
        for solver in state.solver_names
        for budget in state.time_limits
    ]
    for solver, budget in columns:
        table.add_column(f"{solver} {budget}s", justify="right")
    for case in state.cases:
        line = [Text(safe_text(case.instance))]
        for solver, budget in columns:
            row = state.result_by_key.get((case.instance, budget, solver))
            if (
                row
                and metrics.is_eligible_score(row)
                and row.get("quality_ratio") is not None
            ):
                line.append(Text(format_gap(row.get("quality_ratio")), style="number"))
            else:
                line.append(Text(MISSING, style="muted"))
        table.add_row(*line)
    return Group(title, table, Text())


def _head_to_head(state: SuiteState) -> RenderableType | None:
    ours = [name for name in state.solver_names if name.startswith("solverforge")]
    others = [name for name in state.solver_names if not name.startswith("solverforge")]
    if not ours or not others:
        return None
    table = Table(
        box=None,
        padding=(0, 2),
        header_style="table.header",
        title=Text(" SOLVERFORGE HEAD-TO-HEAD ", style="heading"),
        title_justify="left",
    )
    table.add_column("Ours")
    table.add_column("Opponent")
    table.add_column("Budget", justify="right")
    table.add_column("Better", justify="right")
    table.add_column("Equal", justify="right")
    table.add_column("Worse", justify="right")
    table.add_column("Paired", justify="right")
    any_row = False
    for name in ours:
        for other in others:
            for budget in state.time_limits:
                result = metrics.head_to_head(state.results, name, budget, other)
                if result["paired"] == 0 and not (
                    result["ours_only"] or result["other_only"]
                ):
                    continue
                any_row = True
                coverage = (
                    f"{result['paired']} +{result['ours_only']} -{result['other_only']}"
                    if result["ours_only"] or result["other_only"]
                    else str(result["paired"])
                )
                table.add_row(
                    Text(safe_text(name), style=_solver_style(name)),
                    Text(safe_text(other), style=_solver_style(other)),
                    f"{budget}s",
                    Text(str(result["better"]), style="success"),
                    str(result["equal"]),
                    Text(str(result["worse"]), style="failure"),
                    coverage,
                )
    if not any_row:
        return None
    note = Text(
        "Same instance, same budget, eligible validated costs only; +N -N = "
        "instances only one side could score",
        style="muted",
    )
    return Group(table, note, Text())


def _attention(state: SuiteState) -> RenderableType | None:
    lines = metrics.attention_rows(state.results)
    if not lines:
        return None
    text = Text()
    text.append("▲ ATTENTION\n", style="warning")
    for index, line in enumerate(lines):
        prefix = "▲" if index == 0 else "↳"
        text.append(
            f"{prefix}  {safe_text(line)}\n", style="warning" if index == 0 else ""
        )
    return text


def _artifacts(state: SuiteState) -> RenderableType:
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="muted")
    grid.add_column()
    grid.add_row("Results", Text(safe_text(state.csv_path or MISSING)))
    grid.add_row("Run log", Text(safe_text(state.log_path or MISSING)))
    if state.solver_log_dir:
        grid.add_row("Solver logs", Text(safe_text(state.solver_log_dir)))
    if state.postgres_run_id:
        grid.add_row("PostgreSQL run", Text(safe_text(state.postgres_run_id)))
    if state.solver_versions:
        versions = "  ·  ".join(
            f"{safe_text(name)} {safe_text(version)}"
            for name, version in sorted(state.solver_versions.items())
        )
        grid.add_row("Versions", Text(versions, style="muted"))
    return grid


def _failure_detail(state: SuiteState) -> RenderableType | None:
    if state.status != "failed":
        return None
    body = Text()
    body.append(f"{safe_text(state.failure_type or 'Error')}\n", style="failure")
    if state.failure_message:
        body.append(safe_text(state.failure_message) + "\n")
    body.append("\nThe benchmark did not complete.\n", style="bold")
    return Panel(body, title="Failure", border_style="failure", expand=True)


def suite_summary(
    state: SuiteState, *, incomplete_stream: bool = False
) -> list[RenderableType]:
    parts: list[RenderableType] = [_header(state)]
    parts.append(_status_banner(state, incomplete_stream))
    if state.status == "failed":
        detail = _failure_detail(state)
        if detail:
            parts.append(detail)
    parts.append(_counts_line(state))
    if state.late_count:
        parts.append(
            Text(
                "Comparisons include late returns · not public rankings",
                style="warning",
            )
        )
    parts.append(Text())
    if _is_solverforge_only(state):
        only = _solverforge_only_table(state)
        if only:
            parts.append(only)
        else:
            # Huge-scale SolverForge-only runs keep their eligible-score
            # tables (no reference value to compute gaps from).
            for budget in state.time_limits:
                parts.append(_budget_table(state, budget))
    else:
        for budget in state.time_limits:
            parts.append(_budget_table(state, budget))
    head_to_head = _head_to_head(state)
    if head_to_head:
        parts.append(head_to_head)
    attention = _attention(state)
    if attention:
        parts.append(attention)
    parts.append(Text())
    parts.append(_artifacts(state))
    if incomplete_stream:
        parts.append(
            Text(
                "Note: some display events were lost; this summary is "
                "reconciled from the run journal",
                style="warning",
            )
        )
    return parts


def render_run_summary(
    state: RunState, *, incomplete_stream: bool = False
) -> list[RenderableType]:
    parts: list[RenderableType] = []
    for suite_state in state.suites.values():
        parts.extend(suite_summary(suite_state, incomplete_stream=incomplete_stream))
        parts.append(Text())
    if not parts:
        parts = [Text("No benchmark data was recorded.", style="warning")]
    return parts


def render_machine_tail(lines: list[str]) -> RenderableType:
    text = Text()
    for line in lines:
        # Machine tail lines are producer-generated trusted output: print
        # verbatim so piped consumers can copy them unchanged.
        text.append(line + "\n", style="muted")
    return text


def status_word(state: SuiteState) -> str:
    return {
        "planned": "waiting",
        "running": "running",
        "completed": "complete",
        "failed": "failed",
        "interrupted": "interrupted",
    }.get(state.status, state.status)


def counts_for_dashboard(state: SuiteState) -> dict[str, Any]:
    counts = state.outcome_counts
    return {
        "recorded": state.recorded,
        "expected": state.expected_count,
        "feasible": counts.get(metrics.OUTCOME_FEASIBLE, 0),
        "no_solution": counts.get(metrics.OUTCOME_NO_SOLUTION, 0),
        "errors": (
            counts.get(metrics.OUTCOME_ADAPTER_ERROR, 0)
            + counts.get(metrics.OUTCOME_MODEL_INVALID, 0)
            + counts.get(metrics.OUTCOME_INVALID_SOLUTION, 0)
            + counts.get(metrics.OUTCOME_INVALID_START, 0)
        ),
        "late": state.late_count,
    }


def elapsed_now(state: SuiteState) -> float | None:
    if state.elapsed_seconds is not None:
        return state.elapsed_seconds
    if state.started_monotonic is None:
        return None
    return time.monotonic() - state.started_monotonic
