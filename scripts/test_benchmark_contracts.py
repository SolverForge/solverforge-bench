#!/usr/bin/env python3.14
"""Regression tests for shared benchmark publication contracts."""

from __future__ import annotations

import fnmatch
import tempfile
import tomllib
import unittest
from pathlib import Path

from solverforge_bench.execution import run_solver
from solverforge_bench.fair_start import (
    emit_fair_start_witness,
    make_fair_start_witness,
    stable_input_hash,
)
from solverforge_bench.matrix import BenchmarkMatrix, BenchmarkMatrixTracker
from solverforge_bench.model import (
    BenchmarkCase,
    NoSolutionFoundError,
    SolverExecutionError,
    SolverVersion,
)
from solverforge_bench.solver_versions import (
    cargo_dependency_version,
    executable_version,
)
from solverforge_bench.validation import validate_solver_versions


class _TestSolution:
    def __init__(self, value: int) -> None:
        self.value = value

    def model_dump(self, *, mode: str) -> dict[str, int]:
        del mode
        return {"value": self.value}


def _unknown_solver_factory(*, method: str, time_limit: int):
    del time_limit

    def solve(instance, _time_limit):
        witness = make_fair_start_witness(
            benchmark_name="test",
            solver=method,
            planning_state="empty",
            solver_input=instance,
        )
        emit_fair_start_witness(witness)
        raise NoSolutionFoundError(
            "native solver returned UNKNOWN",
            termination_status="no_incumbent",
            native_fields={"native_solver_status": "UNKNOWN"},
        )

    return solve


class _SlowPayload(_TestSolution):
    def model_dump(self, *, mode):
        import time

        time.sleep(1.1)
        return super().model_dump(mode=mode)


def _setup_factory(*, method: str, time_limit: int):
    import time
    from solverforge_bench.fair_start import solver_result

    if method == "startup":
        time.sleep(1.1)

    def solve(instance, limit):
        started = time.monotonic()
        witness = make_fair_start_witness(
            benchmark_name="test",
            solver=method,
            planning_state="empty",
            solver_input=instance,
        )
        emit_fair_start_witness(witness)
        if method == "exit":
            import atexit

            atexit.register(time.sleep, 1.1)
        if method == "setup":
            time.sleep(limit + 0.1)
            assert time.monotonic() - started > limit
        if method == "runaway":
            time.sleep(30)
        payload = _SlowPayload if method == "transfer" else _TestSolution
        return solver_result(payload(0), witness)

    return solve


def _worker_imports(pipe, adapter):
    import sys
    import subprocess
    from cvrp_bench.solver.solver import create_solver

    create_solver(method=adapter, time_limit=1)
    if adapter == "timefold":
        subprocess.run([sys.executable, "-c", "pass"], check=True)
    pipe.send(sorted(set(sys.modules) & {"pyvrp", "highspy", "hygese", "parent_only"}))
    pipe.close()


class ColdStartTests(unittest.TestCase):
    def test_worker_does_not_inherit_or_load_other_adapters(self):
        import sys
        from unittest.mock import patch
        from solverforge_bench.execution import _process_context

        ctx = _process_context()
        with patch.dict(sys.modules, {"parent_only": object()}):
            for adapter in ("pyvrp", "timefold", "timefold", "pyvrp"):
                with self.subTest(adapter=adapter):
                    reader, writer = ctx.Pipe(False)
                    worker = ctx.Process(target=_worker_imports, args=(writer, adapter))
                    worker.start()
                    writer.close()
                    worker.join(15)
                    if worker.is_alive():
                        worker.kill()
                        worker.join()
                    self.assertEqual(worker.exitcode, 0)
                    with reader:
                        self.assertEqual(
                            reader.recv(), ["pyvrp"] if adapter == "pyvrp" else []
                        )
                    worker.close()


class BudgetTests(unittest.TestCase):
    def test_first_poll_does_not_restart_the_budget(self):
        from unittest.mock import patch
        from solverforge_bench.budget import (
            stop_at_deadline,
            worker_deadline,
            remaining_seconds,
        )

        with patch("solverforge_bench.budget.time.monotonic") as clock:
            clock.return_value = 100.0
            with worker_deadline(110.0):
                clock.return_value = 103.0
                expired = stop_at_deadline(10)
                partial = stop_at_deadline(10)
                clock.return_value = 108.0
                self.assertFalse(partial(0))
                self.assertEqual(remaining_seconds(10), 2.0)
                clock.return_value = 111.0
                self.assertTrue(expired(0))
                self.assertTrue(partial(0))
                self.assertEqual(remaining_seconds(10), 0.0)

    def test_inclusive_transfer_cutoff(self):
        from solverforge_bench.budget import exceeded

        for limit in (1, 10, 60, 300):
            self.assertFalse(exceeded(limit + 0.049999, limit))
            self.assertFalse(exceeded(limit + 0.05, limit))
            self.assertTrue(exceeded(limit + 0.050001, limit))


class BenchmarkMatrixTests(unittest.TestCase):
    def test_complete_matrix_has_stable_hash(self) -> None:
        matrix = self._matrix()
        reordered = BenchmarkMatrix.build(
            benchmark_name="test",
            cases=reversed(matrix.cases),
            solvers=reversed(matrix.solvers),
            time_limits_seconds=reversed(matrix.time_limits_seconds),
        )
        tracker = BenchmarkMatrixTracker(matrix)
        for key in reversed(matrix.expected_keys):
            tracker.mark_observed(key)

        tracker.assert_complete()
        self.assertEqual(matrix.expected_count, 8)
        self.assertEqual(matrix.sha256, reordered.sha256)
        self.assertEqual(matrix.sha256, tracker.observed_sha256)

    def test_missing_duplicate_and_unexpected_rows_fail(self) -> None:
        matrix = self._matrix()
        tracker = BenchmarkMatrixTracker(matrix)
        tracker.mark_observed(matrix.expected_keys[0])

        with self.assertRaisesRegex(ValueError, "Duplicate benchmark matrix row"):
            tracker.mark_observed(matrix.expected_keys[0])
        with self.assertRaisesRegex(ValueError, "Unexpected benchmark matrix row"):
            tracker.mark_observed(
                matrix.expected_keys[0].__class__(
                    benchmark_name="test",
                    dataset="dataset",
                    dataset_set="canonical",
                    instance="not-requested",
                    solver="solver-a",
                    time_limit_seconds=1,
                )
            )
        with self.assertRaisesRegex(ValueError, "matrix is incomplete"):
            tracker.assert_complete()

    def test_empty_duplicate_and_nonpositive_inputs_fail_preflight(self) -> None:
        with self.assertRaisesRegex(ValueError, "selected no cases"):
            BenchmarkMatrix.build(
                benchmark_name="test",
                cases=[],
                solvers=["solver-a"],
                time_limits_seconds=[1],
            )
        with self.assertRaisesRegex(ValueError, "selected no time limits"):
            BenchmarkMatrix.build(
                benchmark_name="test",
                cases=[self._case("one")],
                solvers=["solver-a"],
                time_limits_seconds=[],
            )
        with self.assertRaisesRegex(ValueError, "Duplicate benchmark case"):
            BenchmarkMatrix.build(
                benchmark_name="test",
                cases=[self._case("one"), self._case("one")],
                solvers=["solver-a"],
                time_limits_seconds=[1],
            )
        with self.assertRaisesRegex(ValueError, "positive integer"):
            BenchmarkMatrix.build(
                benchmark_name="test",
                cases=[self._case("one")],
                solvers=["solver-a"],
                time_limits_seconds=[0],
            )

    def _matrix(self) -> BenchmarkMatrix:
        return BenchmarkMatrix.build(
            benchmark_name="test",
            cases=[self._case("one"), self._case("two")],
            solvers=["solver-a", "solver-b"],
            time_limits_seconds=[1, 10],
        )

    @staticmethod
    def _case(instance: str) -> BenchmarkCase:
        return BenchmarkCase(
            dataset="dataset",
            dataset_set="canonical",
            instance=instance,
            instance_size=1,
            payload={"instance": instance},
        )


class SolverProvenanceTests(unittest.TestCase):
    def test_cargo_runtime_provenance_uses_lock_and_binary_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cargo_toml = root / "Cargo.toml"
            cargo_toml.write_text(
                """
[package]
name = "adapter"
version = "0.1.0"

[dependencies]
solverforge = "0.19.4"
""".strip()
                + "\n",
                encoding="utf-8",
            )
            (root / "Cargo.lock").write_text(
                """
version = 4

[[package]]
name = "solverforge"
version = "0.19.4"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
""".strip()
                + "\n",
                encoding="utf-8",
            )
            binary = root / "adapter.so"
            binary.write_bytes(b"native runtime")

            version = cargo_dependency_version(
                cargo_toml,
                "solverforge",
                runtime_paths=[binary],
            )("solverforge")

        validate_solver_versions(["solverforge"], {"solverforge": version})
        self.assertEqual(version.version, "0.19.4")
        self.assertEqual(version.metadata["cargo_dependency"]["checksum"], "a" * 64)
        self.assertEqual(
            version.metadata["runtime_artifacts"][0]["kind"], "native_binary"
        )

    def test_cargo_git_provenance_records_the_locked_commit(self) -> None:
        commit = "0123456789abcdef0123456789abcdef01234567"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cargo_toml = root / "Cargo.toml"
            cargo_toml.write_text(
                """
[package]
name = "adapter"
version = "0.1.0"

[dependencies]
solverforge = { git = "https://github.com/SolverForge/solverforge", branch = "feat/x" }
""".strip()
                + "\n",
                encoding="utf-8",
            )
            (root / "Cargo.lock").write_text(
                f"""
version = 4

[[package]]
name = "solverforge"
version = "0.22.0"
source = "git+https://github.com/SolverForge/solverforge?branch=feat%2Fx#{commit}"
""".strip()
                + "\n",
                encoding="utf-8",
            )
            binary = root / "adapter.so"
            binary.write_bytes(b"native runtime")

            version = cargo_dependency_version(
                cargo_toml,
                "solverforge",
                runtime_paths=[binary],
            )("solverforge")

        validate_solver_versions(["solverforge"], {"solverforge": version})
        self.assertEqual(version.version, "0.22.0+git.0123456789ab")
        self.assertEqual(version.metadata["cargo_dependency"]["commit"], commit)
        self.assertEqual(
            version.metadata["cargo_dependency"]["manifest_requirement"],
            "git:https://github.com/SolverForge/solverforge#branch=feat/x",
        )

    def test_executable_provenance_hashes_the_invoked_binary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "solver"
            executable.write_text(
                "#!/bin/sh\nprintf '%s\\n' 'solver 1.2.3'\n",
                encoding="utf-8",
            )
            executable.chmod(0o755)

            version = executable_version(executable)("solver")

        validate_solver_versions(["solver"], {"solver": version})
        self.assertEqual(version.version, "1.2.3")
        self.assertEqual(version.metadata["runtime_artifacts"][0]["kind"], "executable")

    def test_missing_provenance_is_rejected(self) -> None:
        version = SolverVersion(
            solver="solver",
            version="1.0.0",
            source="test",
        )

        with self.assertRaisesRegex(ValueError, "provenance is incomplete"):
            validate_solver_versions(["solver"], {"solver": version})


class SolverExecutionOutcomeTests(unittest.TestCase):
    def check_forfeit_exports(self, row):
        from normalize_results import normalize_global_row
        from solverforge_bench.csv import IncrementalCsvWriter, NORMALIZED_COLUMNS
        from solverforge_bench.etl import (
            benchmark_rows_to_postgres_frame,
            read_csv_frame,
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "forfeit.csv"
            with IncrementalCsvWriter(path) as writer:
                writer.write_row(row.as_dict())
            record = normalize_global_row(
                read_csv_frame(path).row(0, named=True),
                run_id="fixture",
                source_file=path,
            )
            self.assertEqual(set(record), set(NORMALIZED_COLUMNS))
        warehouse = benchmark_rows_to_postgres_frame([row], run_id="fixture").row(
            0, named=True
        )
        for payload in (warehouse["native_fields"], warehouse["row_payload"], record):
            self.assertEqual(payload["termination_status"], "budget_exceeded")
            self.assertEqual(payload["budget_policy"], "wall-receipt-v1")
            self.assertEqual(payload["budget_cutoff_seconds"], 1.05)
            for field in (
                "score",
                "hard_feasible",
                "cost",
                "quality_ratio",
                "solution_artifact",
            ):
                self.assertIsNone(payload.get(field))
        self.assertIsNone(warehouse["cost"])

    def test_setup_without_polling(self):
        from types import SimpleNamespace
        from solverforge_bench.runner import _evaluate, _row
        from solverforge_bench.budget import exceeded

        self.assertTrue(exceeded(373.9188860459981, 300))
        case = BenchmarkCase("fixture", "quick", "one", 1, {"instance": "one"})
        spec = SimpleNamespace(name="test", category="fixture")
        for method in ("exit", "setup", "startup", "transfer", "runaway"):
            with self.subTest(method=method):
                run = run_solver(
                    benchmark_name="test",
                    solver_name=method,
                    solver_factory=_setup_factory,
                    solution_model=_TestSolution,
                    instance=case.payload,
                    time_limit_seconds=1,
                    watchdog_seconds=2.5 if method == "runaway" else 6.0,
                    solver_input_hash=stable_input_hash(case.payload),
                    capture_solver_output=False,
                    show_solver_output=False,
                )
                self.assertTrue(run.fair_start_valid)
                self.assertEqual(run.watchdog_killed, method == "runaway")
                if method == "exit":
                    self.assertEqual(run.solution.value, 0)
                    self.assertLessEqual(run.actual_time_seconds, 1.05)
                    continue
                self.assertIsNone(run.solution)
                evaluation = _evaluate(
                    spec, case=case, run=run, artifact_dir=Path.cwd()
                )
                row = _row(
                    spec=spec,
                    case=case,
                    run=run,
                    evaluation=evaluation,
                    solver_version="test",
                    wall_time_tolerance=1.1,
                )
                self.assertIsNone(row.cost)
                self.assertIsNone(row.hard_feasible)
                self.assertNotIn("score", row.native_fields)
                self.assertEqual(row.as_dict()["budget_cutoff_seconds"], 1.05)
                if method != "runaway":
                    self.check_forfeit_exports(row)
                    self.assertIn("BudgetExceeded", row.run_error)
                    self.assertEqual(
                        row.as_dict()["termination_status"], "budget_exceeded"
                    )

    def test_native_failure_fields_survive_process_boundary(self) -> None:
        instance = {"instance": "one"}
        run = run_solver(
            benchmark_name="test",
            solver_name="solver-a",
            solver_factory=_unknown_solver_factory,
            solution_model=_TestSolution,
            instance=instance,
            time_limit_seconds=1,
            watchdog_seconds=5.0,
            solver_input_hash=stable_input_hash(instance),
            capture_solver_output=False,
            show_solver_output=False,
        )

        self.assertIsNone(run.solution)
        self.assertTrue(run.fair_start_valid)
        self.assertIn("NoSolutionFoundError", run.run_error)
        self.assertEqual(run.native_fields["termination_status"], "no_incumbent")
        self.assertEqual(run.native_fields["native_solver_status"], "UNKNOWN")

    def test_unknown_termination_status_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported solver termination"):
            SolverExecutionError("bad status", termination_status="invented")


class PackagingDiscoveryTests(unittest.TestCase):
    """The wheel build must not depend on compiler scratch directories.

    The package-discovery roots sit above the Rust and Java adapter trees. Those
    trees have no __init__.py, so namespace discovery walks into them and treats
    every directory as a package, including cargo's transient rmeta* scratch
    directories, which exist only while a build runs. When the editable-wheel
    build reads that list after the compiler has cleaned up, it fails on a
    package directory that is already gone. Assert the exclusion holds, because
    the failure it prevents depends on timing and will not reproduce on demand.
    """

    def _excluded(self, name: str, patterns: list[str]) -> bool:
        """setuptools matches exclusion patterns with fnmatch against the path."""
        return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)

    def test_discovery_excludes_solver_build_trees(self) -> None:
        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        find = config["tool"]["setuptools"]["packages"]["find"]

        self.assertTrue(find["where"], "no discovery roots are configured")
        excludes = find.get("exclude", [])
        self.assertTrue(excludes, "no discovery exclusions are configured")
        # Prove the patterns actually match a build tree rather than merely
        # being present: a config key nobody honours is not a guard.
        for sample in (
            "cvrp_bench/solver/solverforge/target",
            "cvrp_bench.solver.rustvrp.target.debug.deps/rmeta8qqu5S",
            "employee_scheduling_bench/solver/solverforge_nrp/target/wheels",
        ):
            self.assertTrue(
                self._excluded(sample, excludes)
                or any(
                    fnmatch.fnmatch(part, pattern)
                    for pattern in excludes
                    for part in Path(sample).parts
                ),
                f"discovery would walk into the build tree at {sample}",
            )

    def test_discovery_roots_still_cover_every_real_package(self) -> None:
        """The roots must keep naming each benchmark package it ships."""
        root = Path(__file__).resolve().parents[1]
        config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        find = config["tool"]["setuptools"]["packages"]["find"]

        roots = [root / where for where in find["where"]]
        for package in (
            "solverforge_bench",
            "cvrp_bench",
            "employee_scheduling_bench",
            "job_shop_bench",
            "hospital_scale_bench",
            "delivery_scale_bench",
        ):
            self.assertTrue(
                any(
                    (candidate / package / "__init__.py").is_file()
                    or any(
                        child.is_dir() and not child.name.startswith((".", "target"))
                        for child in candidate.glob(f"{package}*")
                    )
                    for candidate in roots
                ),
                f"{package} is not reachable from any discovery root",
            )


if __name__ == "__main__":
    unittest.main()
