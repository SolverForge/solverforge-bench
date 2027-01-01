#!/usr/bin/env python3.14
"""Classification, aggregation and state tests for the presentation layer."""

from __future__ import annotations

import unittest
from collections import deque

from solverforge_bench.presentation import metrics
from solverforge_bench.presentation.state import RunState, current_comparison


def row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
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
        "reported_cost": 27591,
        "quality_ratio": 1.0,
        "actual_time_seconds": 9.99,
        "overshoot_seconds": 0.0,
        "wall_time_over_limit": False,
        "watchdog_killed": False,
        "fair_start_valid": True,
        "fair_start_error": None,
        "validation_error": None,
        "reference_cost": 27591,
        "reference_kind": "known_optimum",
    }
    base.update(overrides)
    return base


class ClassifyOutcomeTests(unittest.TestCase):
    def test_feasible(self) -> None:
        self.assertEqual(metrics.classify_outcome(row()), metrics.OUTCOME_FEASIBLE)

    def test_watchdog_kill_wins_over_feasible_cost(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(row(watchdog_killed=True)),
            metrics.OUTCOME_WATCHDOG,
        )

    def test_no_solution_is_not_an_error(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(
                row(
                    termination_status="no_solution",
                    hard_feasible=False,
                    cost=None,
                    run_error="NoSolutionFoundError: all shifts unassigned",
                )
            ),
            metrics.OUTCOME_NO_SOLUTION,
        )

    def test_no_incumbent_with_run_error_is_not_adapter_error(self) -> None:
        # Real failure rows always carry a run_error message; the known
        # termination status must still win.
        self.assertEqual(
            metrics.classify_outcome(
                row(
                    termination_status="no_incumbent",
                    hard_feasible=None,
                    cost=None,
                    run_error="NoIncumbentError: budget exhausted before first plan",
                )
            ),
            metrics.OUTCOME_NO_INCUMBENT,
        )

    def test_proved_infeasible_with_run_error_is_not_adapter_error(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(
                row(
                    termination_status="proved_infeasible",
                    hard_feasible=False,
                    run_error="ProvedInfeasibleError: model has no feasible plan",
                )
            ),
            metrics.OUTCOME_PROVED_INFEASIBLE,
        )

    def test_adapter_error(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(
                row(termination_status="adapter_error", hard_feasible=None, cost=None)
            ),
            metrics.OUTCOME_ADAPTER_ERROR,
        )

    def test_unrecognized_status_with_run_error_is_adapter_error(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(
                row(
                    termination_status=None,
                    hard_feasible=None,
                    cost=None,
                    run_error="OSError: child crashed",
                )
            ),
            metrics.OUTCOME_ADAPTER_ERROR,
        )

    def test_validation_error_beats_feasible_label(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(
                row(validation_error="WrongCostError: mismatch", cost=1)
            ),
            metrics.OUTCOME_INVALID_SOLUTION,
        )

    def test_fair_start_failure_is_its_own_class(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(row(fair_start_valid=False)),
            metrics.OUTCOME_INVALID_START,
        )

    def test_hard_infeasible_returned_plan(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(row(hard_feasible=False, cost=999)),
            metrics.OUTCOME_INFEASIBLE,
        )

    def test_unknown_when_nothing_classifies(self) -> None:
        self.assertEqual(
            metrics.classify_outcome(row(termination_status=None, hard_feasible=None)),
            metrics.OUTCOME_UNKNOWN,
        )


class EligibilityTests(unittest.TestCase):
    def test_eligible_requires_validated_feasible_cost(self) -> None:
        self.assertTrue(metrics.is_eligible_score(row()))
        self.assertFalse(metrics.is_eligible_score(row(cost=None)))
        self.assertFalse(metrics.is_eligible_score(row(validation_error="x")))
        self.assertFalse(metrics.is_eligible_score(row(watchdog_killed=True)))
        self.assertFalse(metrics.is_eligible_score(row(fair_start_valid=False)))
        self.assertFalse(metrics.is_eligible_score(row(hard_feasible=False)))

    def test_late_but_feasible_stays_eligible_score(self) -> None:
        # Late rows remain comparable evidence; the credit policy is a
        # separate surface and is deliberately not implemented here.
        self.assertTrue(metrics.is_eligible_score(row(wall_time_over_limit=True)))


class BudgetStatsTests(unittest.TestCase):
    def test_pending_and_mixed_baselines(self) -> None:
        rows = [row(), row(instance="b", reference_kind="best_known_upper_bound")]
        stats = metrics.budget_stats(rows, 10, ["solverforge", "pyvrp"])
        self.assertEqual(stats["solverforge"].best, 0)
        self.assertIsNone(stats["solverforge"].median_quality_ratio)
        self.assertEqual(
            metrics.head_to_head(rows, "solverforge", 10, "pyvrp")["ours_only"], 0
        )
        self.assertFalse(metrics.is_eligible_score(row(run_error="failed")))
        self.assertFalse(metrics.is_eligible_score(row(fair_start_valid=None)))

    def test_worker_wall_projection(self) -> None:
        from types import SimpleNamespace
        from solverforge_bench.execution import watchdog_limit_seconds
        from solverforge_bench.model import BenchmarkCase, Evaluation, SolverRun
        from solverforge_bench.runner import _row
        from solverforge_bench.presentation.events import attempt_finished_from_row

        case = BenchmarkCase("X", "quick", "sample", 1, None)
        for budget, limit in ((1, 6), (10, 15), (60, 75), (300, 375)):
            self.assertEqual(
                watchdog_limit_seconds(budget, multiplier=1.25, grace_seconds=5), limit
            )
        for wall, tolerance, killed, expected in (
            (300, 1.1, False, metrics.TIMING_WITHIN),
            (330, 1.1, False, metrics.TIMING_OVER_BUDGET),
            (330.000001, 1.1, False, metrics.TIMING_LATE),
            (374, 1.1, False, metrics.TIMING_LATE),
            (340, 1.2, False, metrics.TIMING_OVER_BUDGET),
            (375.01, 1.1, True, metrics.TIMING_WATCHDOG),
        ):
            run = SolverRun(
                "solverforge", 300, wall, 375, killed, None, None, True, None, None, 0
            )
            result = _row(
                spec=SimpleNamespace(name="cvrp", category="list_variable"),
                case=case,
                run=run,
                evaluation=Evaluation(hard_feasible=True, cost=10),
                solver_version="test",
                wall_time_tolerance=tolerance,
            )
            event = attempt_finished_from_row(result, case)
            self.assertEqual(metrics.classify_timing(event), expected)
            self.assertEqual(event["actual_time_seconds"], wall)
            self.assertEqual(event["overshoot_seconds"], wall - 300)
            self.assertEqual(metrics.is_eligible_score(event), not killed)

    def test_wins_ties_and_median_gap(self) -> None:
        rows = [
            row(cost=100, quality_ratio=1.0),
            row(cost=110, quality_ratio=1.1, solver="pyvrp"),
            row(
                instance="X-n106-k14",
                cost=200,
                quality_ratio=1.02,
            ),
            row(instance="X-n106-k14", cost=200, quality_ratio=1.02, solver="pyvrp"),
        ]
        stats = metrics.budget_stats(rows, 10, ["solverforge", "pyvrp"])
        self.assertEqual(stats["solverforge"].best, 1)
        self.assertEqual(stats["solverforge"].tied, 1)
        self.assertEqual(stats["pyvrp"].tied, 1)
        self.assertEqual(stats["pyvrp"].best, 0)
        self.assertEqual(stats["solverforge"].median_quality_ratio, 1.01)

    def test_failed_solver_stays_in_denominator(self) -> None:
        rows = [
            row(cost=100),
            row(
                solver="optimaru",
                termination_status="no_solution",
                hard_feasible=False,
                cost=None,
                run_error="no solution",
            ),
        ]
        stats = metrics.budget_stats(rows, 10, ["solverforge", "optimaru"])
        self.assertEqual(stats["optimaru"].completed, 1)
        self.assertEqual(stats["optimaru"].feasible, 0)
        self.assertEqual(stats["solverforge"].feasible, 1)

    def test_budgets_are_not_mixed(self) -> None:
        rows = [row(cost=100), row(cost=200, time_limit_seconds=60)]
        stats = metrics.budget_stats(rows, 10, ["solverforge"])
        self.assertEqual(stats["solverforge"].completed, 1)


class HeadToHeadTests(unittest.TestCase):
    def test_paired_comparison(self) -> None:
        rows = [
            row(cost=100),
            row(solver="pyvrp", cost=110),
            row(instance="b", cost=120),
            row(instance="b", solver="pyvrp", cost=120),
            row(instance="c", cost=130),
            row(instance="c", solver="pyvrp", cost=125),
        ]
        result = metrics.head_to_head(rows, "solverforge", 10, "pyvrp")
        self.assertEqual(result["better"], 1)
        self.assertEqual(result["equal"], 1)
        self.assertEqual(result["worse"], 1)
        self.assertEqual(result["paired"], 3)

    def test_missing_solution_counted_separately(self) -> None:
        rows = [
            row(instance="c", cost=100),
            row(instance="b", cost=110),
            row(instance="b", solver="pyvrp", cost=90),
            row(
                solver="pyvrp",
                instance="c",
                termination_status="no_solution",
                hard_feasible=False,
                cost=None,
            ),
        ]
        result = metrics.head_to_head(rows, "solverforge", 10, "pyvrp")
        self.assertEqual(result["paired"], 1)
        self.assertEqual(result["better"], 0)
        self.assertEqual(result["worse"], 1)
        self.assertEqual(result["ours_only"], 1)
        self.assertEqual(result["other_only"], 0)


class RecentBestTests(unittest.TestCase):
    def test_recent_best_picks_min_eligible_cost(self) -> None:
        rows = [
            row(cost=120),
            row(solver="pyvrp", cost=100),
            row(
                instance="b",
                termination_status="no_solution",
                hard_feasible=False,
                cost=None,
            ),
        ]
        best = metrics.recent_best(rows, limit=6)
        self.assertEqual(len(best), 2)
        self.assertEqual(best[0]["best_solver"], "pyvrp")
        self.assertIsNone(best[1]["best_solver"])


class AttentionTests(unittest.TestCase):
    def test_attention_lines_cover_failures(self) -> None:
        rows = [
            row(),
            row(
                instance="b",
                termination_status="no_solution",
                hard_feasible=False,
                cost=None,
            ),
            row(instance="c", watchdog_killed=True, cost=None, hard_feasible=False),
        ]
        lines = metrics.attention_rows(rows)
        self.assertEqual(len(lines), 2)
        self.assertIn("No solution", lines[0])
        self.assertIn("Watchdog", lines[1])


class RunStateTests(unittest.TestCase):
    def _planned(self, state: RunState) -> None:
        state.apply(
            {
                "type": "run_planned",
                "benchmark": "cvrp",
                "title": "CVRP",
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
                "output_path": "/tmp/out.csv",
                "log_path": "/tmp/run.log",
                "solver_log_dir": "/tmp/logs",
                "cpus": "0",
                "cases": [
                    {
                        "instance": "a",
                        "dataset": "X",
                        "dataset_set": "s",
                        "instance_size": None,
                        "index": 0,
                    },
                    {
                        "instance": "b",
                        "dataset": "X",
                        "dataset_set": "s",
                        "instance_size": None,
                        "index": 1,
                    },
                ],
            }
        )

    def test_attempt_lifecycle(self) -> None:
        state = RunState()
        self._planned(state)
        suite = state.suite("cvrp")
        assert suite is not None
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
                **row(),
            }
        )
        self.assertEqual(suite.recorded, 1)
        self.assertEqual(suite.status, "running")
        comparison = current_comparison(suite)
        self.assertEqual(len(comparison), 2)
        views = {c["solver"]: c["view"] for c in comparison}
        self.assertEqual(views["solverforge"], "done")
        self.assertEqual(views["pyvrp"], "pending")

    def test_completed_run_marks_suite(self) -> None:
        state = RunState()
        self._planned(state)
        state.apply(
            {
                "type": "run_completed",
                "recorded": 4,
                "expected": 4,
                "elapsed_seconds": 30.0,
                "csv_path": "/tmp/out.csv",
                "log_path": "/tmp/run.log",
                "solver_log_dir": "/tmp/logs",
                "postgres_run_id": None,
                "solver_versions": {"solverforge": "0.32.2"},
            }
        )
        suite = state.suite("cvrp")
        assert suite is not None
        self.assertEqual(suite.status, "completed")
        self.assertEqual(suite.elapsed_seconds, 30.0)

    def test_journal_replay_is_identical(self) -> None:
        events: deque[dict[str, object]] = deque()
        state_a = RunState()
        self._planned(state_a)
        events.append({"type": "run_planned"})
        state_b = RunState()
        self._planned(state_b)
        self.assertEqual(state_a.suite("cvrp").recorded, state_b.suite("cvrp").recorded)

    def test_failure_preserves_recorded_count(self) -> None:
        state = RunState()
        self._planned(state)
        state.apply(
            {
                "type": "attempt_finished",
                "benchmark": "cvrp",
                **row(),
            }
        )
        state.apply(
            {
                "type": "run_failed",
                "error_type": "OSError",
                "message": "disk full",
                "recorded": 1,
                "expected": 4,
                "csv_path": None,
                "log_path": None,
            }
        )
        suite = state.suite("cvrp")
        assert suite is not None
        self.assertEqual(suite.status, "failed")
        self.assertEqual(suite.recorded, 1)


if __name__ == "__main__":
    unittest.main()
