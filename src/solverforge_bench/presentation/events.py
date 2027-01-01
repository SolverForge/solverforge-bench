"""Typed presentation events projected from the shared runner.

Events are plain JSON-serializable dicts: they are appended to a run-scoped
journal file, which is the only transport to the renderer process. Events carry
projections of existing framework data (``BenchmarkRow``, matrix, versions);
they never carry instance payloads, solution objects, fair-start witnesses,
database URLs, or environment dumps.
"""

from __future__ import annotations

import os
from typing import Any

EVENT_MAX_FIELD_CHARS = 4096


def event(event_type: str, **fields: Any) -> dict[str, Any]:
    """Build a presentation event payload."""

    payload: dict[str, Any] = {"type": event_type, **fields}
    return payload


def cpu_affinity() -> str:
    """Comma-separated CPU list of the current process, when readable."""

    try:
        return ",".join(str(cpu) for cpu in sorted(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return ""


def journal_header(producer_pid: int, benchmark: str) -> dict[str, Any]:
    return event(
        "journal_header",
        producer_pid=producer_pid,
        producer_ppid=os.getppid(),
        benchmark=benchmark,
    )


def run_planned(
    *,
    benchmark: str,
    title: str,
    category: str,
    solvers: list[dict[str, str]],
    time_limits: list[int],
    expected_count: int,
    matrix_sha256: str,
    run_kind: str,
    nightly: bool,
    wall_time_tolerance: float,
    output_path: str,
    log_path: str,
    solver_log_dir: str,
    cpus: str,
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    return event(
        "run_planned",
        benchmark=benchmark,
        title=title,
        category=category,
        solvers=solvers,
        time_limits=time_limits,
        expected_count=expected_count,
        matrix_sha256=matrix_sha256,
        run_kind=run_kind,
        nightly=nightly,
        wall_time_tolerance=wall_time_tolerance,
        output_path=output_path,
        log_path=log_path,
        solver_log_dir=solver_log_dir,
        cpus=cpus,
        cases=cases,
    )


def persistence_opened(
    *, benchmark: str, csv_path: str, log_path: str, postgres_run_id: str | None
) -> dict[str, Any]:
    return event(
        "persistence_opened",
        benchmark=benchmark,
        csv_path=csv_path,
        log_path=log_path,
        postgres_run_id=postgres_run_id,
    )


def lock_waiting(benchmark: str, lock_path: str) -> dict[str, Any]:
    return event("lock_waiting", benchmark=benchmark, lock_path=lock_path)


def lock_acquired(benchmark: str, lock_path: str) -> dict[str, Any]:
    return event("lock_acquired", benchmark=benchmark, lock_path=lock_path)


def case_started(
    *,
    benchmark: str,
    index: int,
    total: int,
    dataset: str,
    dataset_set: str,
    instance: str,
    instance_size: str | None,
) -> dict[str, Any]:
    return event(
        "case_started",
        benchmark=benchmark,
        index=index,
        total=total,
        dataset=dataset,
        dataset_set=dataset_set,
        instance=instance,
        instance_size=instance_size,
    )


def attempt_started(
    *,
    benchmark: str,
    instance: str,
    solver: str,
    time_limit_seconds: int,
    watchdog_seconds: float,
    start_monotonic: float,
) -> dict[str, Any]:
    return event(
        "attempt_started",
        benchmark=benchmark,
        instance=instance,
        solver=solver,
        time_limit_seconds=time_limit_seconds,
        watchdog_seconds=watchdog_seconds,
        start_monotonic=start_monotonic,
    )


def attempt_finished_from_row(row: Any, case: Any) -> dict[str, Any]:
    """Project a completed ``BenchmarkRow`` into an ``attempt_finished`` event.

    The projection is display data only: identity, outcome, timing and score
    fields. Reference kind comes from the case's native fields so quality
    columns can distinguish proven optima from best-known upper bounds.
    """

    native_fields = getattr(row, "native_fields", {}) or {}
    return event(
        "attempt_finished",
        benchmark=row.benchmark_name,
        dataset=row.dataset,
        dataset_set=row.dataset_set,
        instance=row.instance,
        solver=row.solver,
        time_limit_seconds=row.time_limit_seconds,
        termination_status=native_fields.get("termination_status"),
        run_error=row.run_error,
        hard_feasible=row.hard_feasible,
        cost=row.cost,
        reported_cost=row.reported_cost,
        quality_ratio=row.quality_ratio,
        actual_time_seconds=row.actual_time_seconds,
        overshoot_seconds=row.overshoot_seconds,
        wall_time_over_limit=row.wall_time_over_limit,
        watchdog_killed=row.watchdog_killed,
        fair_start_valid=row.fair_start_valid,
        fair_start_error=row.fair_start_error,
        validation_error=row.validation_error,
        reference_cost=row.reference_cost,
        reference_kind=case.native_fields.get("reference_kind"),
    )


def run_completed(
    *,
    benchmark: str,
    recorded: int,
    expected: int,
    elapsed_seconds: float,
    csv_path: str,
    log_path: str,
    solver_log_dir: str,
    postgres_run_id: str | None,
    solver_versions: dict[str, str],
) -> dict[str, Any]:
    return event(
        "run_completed",
        benchmark=benchmark,
        recorded=recorded,
        expected=expected,
        elapsed_seconds=elapsed_seconds,
        csv_path=csv_path,
        log_path=log_path,
        solver_log_dir=solver_log_dir,
        postgres_run_id=postgres_run_id,
        solver_versions=solver_versions,
    )


def run_failed(
    *,
    benchmark: str,
    error_type: str,
    message: str,
    recorded: int,
    expected: int,
    csv_path: str | None,
    log_path: str | None,
) -> dict[str, Any]:
    return event(
        "run_failed",
        benchmark=benchmark,
        error_type=error_type,
        message=message[:EVENT_MAX_FIELD_CHARS],
        recorded=recorded,
        expected=expected,
        csv_path=csv_path,
        log_path=log_path,
    )


def run_interrupted(
    *,
    benchmark: str,
    recorded: int,
    expected: int,
    csv_path: str | None,
    log_path: str | None,
) -> dict[str, Any]:
    return event(
        "run_interrupted",
        benchmark=benchmark,
        recorded=recorded,
        expected=expected,
        csv_path=csv_path,
        log_path=log_path,
    )
