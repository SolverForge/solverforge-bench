"""Presentation run state: what the renderer knows, derived only from events.

State is rebuilt identically from a journal replay, so the final summary is
always reconciled against the producer's complete event stream rather than
whatever fragments survived live polling.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Mapping

from solverforge_bench.presentation import metrics
from solverforge_bench.presentation import suites as suite_registry


@dataclass
class CaseView:
    instance: str
    dataset: str
    dataset_set: str
    instance_size: str | None
    order: int


@dataclass
class ActiveAttempt:
    instance: str
    solver: str
    time_limit_seconds: int
    watchdog_seconds: float
    start_monotonic: float


@dataclass
class SuiteState:
    benchmark: str
    title: str
    category: str
    solvers: list[dict[str, str]] = field(default_factory=list)
    solver_names: list[str] = field(default_factory=list)
    time_limits: list[int] = field(default_factory=list)
    expected_count: int = 0
    matrix_sha256: str = ""
    run_kind: str = ""
    nightly: bool = False
    wall_time_tolerance: float = 1.1
    output_path: str = ""
    log_path: str = ""
    solver_log_dir: str = ""
    cpus: str = ""
    cases: list[CaseView] = field(default_factory=list)
    current_case: CaseView | None = None
    active_attempt: ActiveAttempt | None = None
    results: list[dict[str, Any]] = field(default_factory=list)
    recorded: int = 0
    started_monotonic: float | None = None
    elapsed_seconds: float | None = None
    csv_path: str = ""
    postgres_run_id: str | None = None
    solver_versions: dict[str, str] = field(default_factory=dict)
    status: str = "planned"  # planned|running|completed|failed|interrupted
    failure_message: str | None = None
    failure_type: str | None = None
    interrupted_recorded: int | None = None
    lock_waiting: bool = False
    result_by_key: dict[tuple[str, int, str], dict[str, Any]] = field(
        default_factory=dict
    )

    @property
    def presentation(self) -> suite_registry.SuitePresentation:
        return suite_registry.presentation_for(self.benchmark)

    @property
    def completed_cases(self) -> int:
        if not self.cases or not self.time_limits or not self.solver_names:
            return 0
        per_case = len(self.solver_names) * len(self.time_limits)
        return self.recorded // per_case

    @property
    def outcome_counts(self) -> dict[str, int]:
        return metrics.count_outcomes(self.results)

    @property
    def late_count(self) -> int:
        return sum(1 for row in self.results if row.get("wall_time_over_limit"))


class RunState:
    """Aggregated state for one journal (one suite run, or a nightly's suites)."""

    def __init__(self) -> None:
        self.suites: dict[str, SuiteState] = {}
        self.producer_pids: set[int] = set()
        self.exited_pids: set[int] = set()
        self.anchor_pids: set[int] = set()
        self.producer_exit_status: int | None = None
        self.exit_seen_benchmark: str | None = None
        self.lost_lines = False

    def apply(self, event: Mapping[str, Any]) -> None:
        kind = event.get("type")
        if kind == "journal_header":
            pid = event.get("producer_pid")
            if isinstance(pid, int):
                if event.get("anchor"):
                    self.anchor_pids.add(pid)
                else:
                    self.producer_pids.add(pid)
            return
        if kind == "producer_exit":
            pid = event.get("producer_pid")
            if isinstance(pid, int):
                self.producer_pids.add(pid)
                self.exited_pids.add(pid)
            status = event.get("status")
            if isinstance(status, int):
                self.producer_exit_status = status
            self.exit_seen_benchmark = event.get("benchmark")
            return
        handler = getattr(self, f"_on_{kind}", None)
        if handler is not None:
            handler(event)

    def producers_all_exited(self) -> bool:
        """Every real producer that announced itself has exited."""

        return bool(self.producer_pids) and self.producer_pids <= self.exited_pids

    def _route(self, event: Mapping[str, Any]) -> SuiteState | None:
        """Route an event to its suite by benchmark tag when present."""

        benchmark = event.get("benchmark")
        if isinstance(benchmark, str):
            return self.suites.get(benchmark)
        return self._latest_running()

    # -- event handlers ---------------------------------------------------

    def _on_run_planned(self, event: Mapping[str, Any]) -> None:
        benchmark = str(event.get("benchmark", "unknown"))
        state = self.suites.setdefault(
            benchmark,
            SuiteState(
                benchmark=benchmark,
                title=str(event.get("title") or benchmark),
                category=str(event.get("category", "")),
            ),
        )
        state.solvers = list(event.get("solvers", []))
        state.solver_names = [str(s.get("name")) for s in state.solvers]
        state.time_limits = [int(v) for v in event.get("time_limits", [])]
        state.expected_count = int(event.get("expected_count", 0))
        state.matrix_sha256 = str(event.get("matrix_sha256", ""))
        state.run_kind = str(event.get("run_kind", ""))
        state.nightly = bool(event.get("nightly", False))
        tolerance = event.get("wall_time_tolerance")
        if isinstance(tolerance, (int, float)) and tolerance > 0:
            state.wall_time_tolerance = float(tolerance)
        state.output_path = str(event.get("output_path", ""))
        state.log_path = str(event.get("log_path", ""))
        state.solver_log_dir = str(event.get("solver_log_dir", ""))
        state.cpus = str(event.get("cpus", ""))
        state.cases = [
            CaseView(
                instance=str(case.get("instance", "")),
                dataset=str(case.get("dataset", "")),
                dataset_set=str(case.get("dataset_set", "")),
                instance_size=case.get("instance_size"),
                order=int(case.get("index", 0)),
            )
            for case in event.get("cases", [])
        ]
        state.started_monotonic = state.started_monotonic or time.monotonic()
        state.status = "running"

    def _on_persistence_opened(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is None:
            return
        state.csv_path = str(event.get("csv_path", state.csv_path))
        postgres_run_id = event.get("postgres_run_id")
        state.postgres_run_id = str(postgres_run_id) if postgres_run_id else None

    def _on_lock_waiting(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is not None:
            state.lock_waiting = True

    def _on_lock_acquired(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is not None:
            state.lock_waiting = False

    def _on_case_started(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is None:
            return
        view = CaseView(
            instance=str(event.get("instance", "")),
            dataset=str(event.get("dataset", "")),
            dataset_set=str(event.get("dataset_set", "")),
            instance_size=event.get("instance_size"),
            order=int(event.get("index", 0)),
        )
        if not any(case.instance == view.instance for case in state.cases):
            state.cases.append(view)
        state.current_case = view

    def _on_attempt_started(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is None:
            return
        instance = str(event.get("instance", ""))
        state.active_attempt = ActiveAttempt(
            instance=instance,
            solver=str(event.get("solver", "")),
            time_limit_seconds=int(event.get("time_limit_seconds", 0)),
            watchdog_seconds=float(event.get("watchdog_seconds", 0.0)),
            start_monotonic=float(event.get("start_monotonic", time.monotonic())),
        )
        if state.current_case is None or state.current_case.instance != instance:
            state.current_case = CaseView(
                instance=instance,
                dataset="",
                dataset_set="",
                instance_size=None,
                order=0,
            )

    def _on_attempt_finished(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is None:
            return
        row = dict(event)
        key = (
            str(row.get("instance")),
            int(row.get("time_limit_seconds", 0)),
            str(row.get("solver")),
        )
        attempt = state.active_attempt
        if attempt and key == (
            attempt.instance,
            attempt.time_limit_seconds,
            attempt.solver,
        ):
            state.active_attempt = None
        state.result_by_key[key] = row
        state.results.append(row)
        state.recorded += 1
        state.status = "running"

    def _on_run_completed(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is None:
            return
        state.recorded = int(event.get("recorded", state.recorded))
        state.expected_count = int(event.get("expected", state.expected_count))
        state.elapsed_seconds = float(event.get("elapsed_seconds", 0.0))
        state.csv_path = str(event.get("csv_path", state.csv_path))
        state.log_path = str(event.get("log_path", state.log_path))
        state.solver_log_dir = str(event.get("solver_log_dir", state.solver_log_dir))
        postgres_run_id = event.get("postgres_run_id")
        state.postgres_run_id = str(postgres_run_id) if postgres_run_id else None
        state.solver_versions = {
            str(k): str(v) for k, v in dict(event.get("solver_versions", {})).items()
        }
        state.active_attempt = None
        state.status = "completed"

    def _on_run_failed(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is None:
            return
        state.status = "failed"
        state.failure_type = str(event.get("error_type", "Error"))
        state.failure_message = str(event.get("message", ""))
        state.recorded = int(event.get("recorded", state.recorded))
        state.expected_count = int(event.get("expected", state.expected_count))
        state.csv_path = str(event.get("csv_path") or state.csv_path)
        state.log_path = str(event.get("log_path") or state.log_path)
        state.active_attempt = None

    def _on_run_interrupted(self, event: Mapping[str, Any]) -> None:
        state = self._route(event)
        if state is None:
            return
        state.status = "interrupted"
        state.recorded = int(event.get("recorded", state.recorded))
        state.interrupted_recorded = state.recorded
        state.expected_count = int(event.get("expected", state.expected_count))
        state.csv_path = str(event.get("csv_path") or state.csv_path)
        state.log_path = str(event.get("log_path") or state.log_path)
        state.active_attempt = None

    # -- helpers ----------------------------------------------------------

    def _latest_running(self) -> SuiteState | None:
        for state in reversed(list(self.suites.values())):
            if state.status in {"planned", "running"}:
                return state
        return None

    def suite(self, benchmark: str) -> SuiteState | None:
        return self.suites.get(benchmark)

    @property
    def all_results(self) -> list[dict[str, Any]]:
        return [row for state in self.suites.values() for row in state.results]

    def producer_alive(self, pid: int | None) -> bool:
        if pid is None:
            return False
        try:
            import os

            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True


def current_comparison(state: SuiteState) -> list[dict[str, Any]]:
    """Rows for the current instance+budget: completed results, running, pending.

    Solver order is stable (execution order); running and pending solvers are
    shown as such and never counted as losses.
    """

    attempt = state.active_attempt
    case = state.current_case
    if case is None:
        return []
    if attempt is not None:
        budget = attempt.time_limit_seconds
    elif state.results and state.results[-1]["instance"] == case.instance:
        budget = int(state.results[-1]["time_limit_seconds"])
    else:
        return []
    rows: list[dict[str, Any]] = []
    for solver in state.solver_names:
        recorded = state.result_by_key.get((case.instance, budget, solver))
        if recorded is not None:
            rows.append({**recorded, "view": "done"})
        elif attempt and solver == attempt.solver:
            rows.append(
                {
                    "instance": case.instance,
                    "solver": solver,
                    "time_limit_seconds": budget,
                    "view": "running",
                }
            )
        else:
            rows.append(
                {
                    "instance": case.instance,
                    "solver": solver,
                    "time_limit_seconds": budget,
                    "view": "pending",
                }
            )
    return rows


def defaultdict_factory() -> defaultdict:
    return defaultdict(list)
