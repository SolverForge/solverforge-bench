"""Pure result classification and descriptive comparison metrics.

Every displayed number originates here, from recorded row projections at full
precision. These are descriptive statistics over validated, comparable rows:
they never implement a credit or ranking policy, never treat pending attempts
as losses, and never manufacture scores for missing solutions.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Mapping

# Primary outcome classes, mutually exclusive, resolved in priority order.
OUTCOME_WATCHDOG = "watchdog"
OUTCOME_INVALID_START = "invalid_start"
OUTCOME_INVALID_SOLUTION = "invalid_solution"
OUTCOME_ADAPTER_ERROR = "adapter_error"
OUTCOME_MODEL_INVALID = "model_invalid"
OUTCOME_NO_SOLUTION = "no_solution"
OUTCOME_NO_INCUMBENT = "no_incumbent"
OUTCOME_PROVED_INFEASIBLE = "proved_infeasible"
OUTCOME_INFEASIBLE = "infeasible"
OUTCOME_FEASIBLE = "feasible"
OUTCOME_UNKNOWN = "unknown"

OUTCOME_LABELS = {
    OUTCOME_WATCHDOG: "Watchdog",
    OUTCOME_INVALID_START: "Invalid start",
    OUTCOME_INVALID_SOLUTION: "Invalid solution",
    OUTCOME_ADAPTER_ERROR: "Solver error",
    OUTCOME_MODEL_INVALID: "Invalid model",
    OUTCOME_NO_SOLUTION: "No solution",
    OUTCOME_NO_INCUMBENT: "No incumbent",
    OUTCOME_PROVED_INFEASIBLE: "Proven infeasible",
    OUTCOME_INFEASIBLE: "Infeasible",
    OUTCOME_FEASIBLE: "Feasible",
    OUTCOME_UNKNOWN: "Unknown",
}

# Timing is a separate dimension from the outcome.
TIMING_WITHIN = "within"
TIMING_OVER_BUDGET = "over_budget"
TIMING_LATE = "late"
TIMING_WATCHDOG = "timing_watchdog"


def classify_outcome(row: Mapping[str, object]) -> str:
    """Classify the primary outcome of a recorded row projection."""

    if row.get("watchdog_killed"):
        return OUTCOME_WATCHDOG
    if row.get("fair_start_valid") is False:
        return OUTCOME_INVALID_START
    if row.get("validation_error"):
        return OUTCOME_INVALID_SOLUTION
    status = row.get("termination_status")
    if status == "watchdog_timeout":
        return OUTCOME_WATCHDOG
    # The failure path always carries a run_error message, so known
    # termination statuses are classified first; run_error only resolves
    # otherwise-unrecognized failures into adapter errors.
    if status == "no_solution":
        return OUTCOME_NO_SOLUTION
    if status == "no_incumbent":
        return OUTCOME_NO_INCUMBENT
    if status == "proved_infeasible":
        return OUTCOME_PROVED_INFEASIBLE
    if status == "model_invalid":
        return OUTCOME_MODEL_INVALID
    if status == "adapter_error" or row.get("run_error"):
        return OUTCOME_ADAPTER_ERROR
    if row.get("hard_feasible") is True:
        return OUTCOME_FEASIBLE
    if row.get("hard_feasible") is False:
        return OUTCOME_INFEASIBLE
    return OUTCOME_UNKNOWN


def classify_timing(row: Mapping[str, object]) -> str:
    if row.get("watchdog_killed"):
        return TIMING_WATCHDOG
    if row.get("wall_time_over_limit"):
        return TIMING_LATE
    if row.get("overshoot_seconds", 0):
        return TIMING_OVER_BUDGET
    return TIMING_WITHIN


def is_eligible_score(row: Mapping[str, object]) -> bool:
    """Whether the row carries a validated, comparable objective value."""

    return (
        classify_outcome(row) == OUTCOME_FEASIBLE
        and row.get("fair_start_valid") is True
        and row.get("cost") is not None
    )


def classify_reference(row: Mapping[str, object]) -> str | None:
    """Reference kind of the row's baseline, when the case carries one."""

    kind = row.get("reference_kind")
    return str(kind) if kind else None


@dataclass
class SolverBudgetStats:
    solver: str
    completed: int = 0
    feasible: int = 0
    best: int = 0
    tied: int = 0
    late: int = 0
    errors: int = 0
    watchdog: int = 0
    gaps: list[float] = field(default_factory=list)
    costs: list[float] = field(default_factory=list)

    @property
    def median_quality_ratio(self) -> float | None:
        return statistics.median(self.gaps) if self.gaps else None

    @property
    def median_cost(self) -> float | None:
        return statistics.median(self.costs) if self.costs else None


def budget_stats(
    rows: Iterable[Mapping[str, object]], budget: int, solvers: Iterable[str]
) -> dict[str, SolverBudgetStats]:
    """Descriptive per-solver statistics for one time budget.

    Wins and ties are computed per instance over eligible scores only. Rows of
    solvers with no eligible score never remove other solvers from coverage:
    the denominators are the recorded rows per solver.
    """

    rows = list(rows)
    stats = {solver: SolverBudgetStats(solver=solver) for solver in solvers}
    by_instance: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    for row in rows:
        if row.get("time_limit_seconds") != budget:
            continue
        solver = str(row.get("solver"))
        bucket = stats.get(solver)
        if bucket is None:
            continue
        bucket.completed += 1
        outcome = classify_outcome(row)
        if outcome in {
            OUTCOME_ADAPTER_ERROR,
            OUTCOME_MODEL_INVALID,
            OUTCOME_INVALID_SOLUTION,
            OUTCOME_INVALID_START,
            OUTCOME_UNKNOWN,
        }:
            bucket.errors += 1
        if outcome == OUTCOME_WATCHDOG:
            bucket.watchdog += 1
        if row.get("wall_time_over_limit"):
            bucket.late += 1
        if outcome == OUTCOME_FEASIBLE:
            bucket.feasible += 1
        if is_eligible_score(row):
            bucket.costs.append(float(row["cost"]))  # type: ignore[arg-type]
            ratio = row.get("quality_ratio")
            if isinstance(ratio, (int, float)):
                bucket.gaps.append(float(ratio))
        by_instance[str(row.get("instance"))].append(row)
    kinds = {
        classify_reference(row)
        for group in by_instance.values()
        for row in group
        if is_eligible_score(row) and row.get("quality_ratio") is not None
    }
    if len(kinds) != 1 or None in kinds:
        for bucket in stats.values():
            bucket.gaps.clear()
    for instance_rows in by_instance.values():
        if {row.get("solver") for row in instance_rows} != stats.keys():
            continue
        eligible = [
            row
            for row in instance_rows
            if is_eligible_score(row) and row.get("time_limit_seconds") == budget
        ]
        if not eligible:
            continue
        best_cost = min(float(row["cost"]) for row in eligible)  # type: ignore[arg-type]
        winners = sorted(
            {
                str(row.get("solver"))
                for row in eligible
                if float(row["cost"]) == best_cost  # type: ignore[arg-type]
            }
        )
        for name in winners:
            bucket = stats.get(name)
            if bucket is None:
                continue
            if len(winners) == 1:
                bucket.best += 1
            else:
                bucket.tied += 1
    return stats


def head_to_head(
    rows: Iterable[Mapping[str, object]], ours: str, budget: int, other: str
) -> dict[str, int]:
    """Better/equal/worse counts of ``ours`` against ``other`` at one budget.

    Only instances where both solvers hold eligible scores are compared. The
    ``paired`` denominator states that explicitly; instances where only one
    side has an eligible score are reported separately, never dropped silently.
    """

    by_instance: dict[str, dict[str, Mapping[str, object]]] = defaultdict(dict)
    for row in rows:
        if row.get("time_limit_seconds") != budget:
            continue
        solver = str(row.get("solver"))
        if solver not in {ours, other}:
            continue
        by_instance[str(row.get("instance"))][solver] = row
    result = {
        "better": 0,
        "equal": 0,
        "worse": 0,
        "paired": 0,
        "ours_only": 0,
        "other_only": 0,
    }
    for pair in by_instance.values():
        if ours not in pair or other not in pair:
            continue
        ours_row = pair[ours] if is_eligible_score(pair[ours]) else None
        other_row = pair[other] if is_eligible_score(pair[other]) else None
        if ours_row is None and other_row is None:
            continue
        if ours_row is None:
            result["other_only"] += 1
            continue
        if other_row is None:
            result["ours_only"] += 1
            continue
        ours_cost = float(ours_row["cost"])  # type: ignore[arg-type]
        other_cost = float(other_row["cost"])  # type: ignore[arg-type]
        result["paired"] += 1
        if ours_cost < other_cost:
            result["better"] += 1
        elif ours_cost == other_cost:
            result["equal"] += 1
        else:
            result["worse"] += 1
    return result


def count_outcomes(rows: Iterable[Mapping[str, object]]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[classify_outcome(row)] += 1
    return dict(counts)


def count_timing(rows: Iterable[Mapping[str, object]]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[classify_timing(row)] += 1
    return dict(counts)


def recent_best(
    rows: Iterable[Mapping[str, object]], limit: int = 6
) -> list[dict[str, object]]:
    """One line per most-recent completed instance/budget: the best eligible score."""

    ordered = list(rows)
    groups: dict[tuple[str, int], list[Mapping[str, object]]] = defaultdict(list)
    for row in ordered:
        groups[
            (str(row.get("instance")), int(row.get("time_limit_seconds", 0)))
        ].append(row)
    result: list[dict[str, object]] = []
    for (instance, budget), group in groups.items():
        eligible = [row for row in group if is_eligible_score(row)]
        if not eligible:
            result.append(
                {
                    "instance": instance,
                    "budget": budget,
                    "best_solver": None,
                    "cost": None,
                    "quality_ratio": None,
                    "actual": None,
                }
            )
            continue
        best = min(eligible, key=lambda row: float(row["cost"]))  # type: ignore[arg-type]
        result.append(
            {
                "instance": instance,
                "budget": budget,
                "best_solver": best.get("solver"),
                "cost": best.get("cost"),
                "quality_ratio": best.get("quality_ratio"),
                "actual": best.get("actual_time_seconds"),
            }
        )
    return result[-limit:]


def attention_rows(rows: Iterable[Mapping[str, object]], limit: int = 8) -> list[str]:
    """Short human lines for no-solution, error, watchdog and invalid outcomes."""

    lines: list[str] = []
    for row in rows:
        outcome = classify_outcome(row)
        if outcome == OUTCOME_FEASIBLE:
            continue
        identity = (
            f"{row.get('instance')} · {row.get('solver')} · "
            f"{row.get('time_limit_seconds')}s"
        )
        lines.append(f"{identity} — {OUTCOME_LABELS[outcome]}")
        if len(lines) >= limit:
            break
    return lines
