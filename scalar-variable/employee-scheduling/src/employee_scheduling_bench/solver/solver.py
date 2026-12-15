from functools import partial
from pathlib import Path
from typing import Callable, Iterable

from employee_scheduling_bench.domain.models import Instance
from solverforge_bench.model import SolverResult, SolverVersion
from solverforge_bench.solver_versions import (
    cargo_dependency_version,
    executable_version,
    maven_property_version,
    python_distribution_version,
    versions_for_solvers,
)
from solverforge_bench.thread_study import thread_variant_count, thread_variant_methods

SolverFn = Callable[[Instance, int], SolverResult]
AVAILABLE_METHODS = [
    "solverforge",
    "solverforge-py",
    "timefold",
    "ortools",
    "highs",
    "optimaru",
    *thread_variant_methods(),
]
DEFAULT_METHODS = [
    "solverforge",
    "solverforge-py",
    "timefold",
    "ortools",
    "highs",
    "optimaru",
]
_SOLVER_DIR = Path(__file__).resolve().parent


def _load_solverforge() -> SolverFn:
    from employee_scheduling_bench.solver.solverforge import solve_with_solverforge

    return solve_with_solverforge


def _load_solverforge_py() -> SolverFn:
    from employee_scheduling_bench.solver.solverforge_py import (
        solve_with_solverforge_py,
    )

    return solve_with_solverforge_py


def _load_timefold() -> SolverFn:
    from employee_scheduling_bench.solver.timefold import solve_with_timefold

    return solve_with_timefold


def _load_optimaru() -> SolverFn:
    from employee_scheduling_bench.solver.optimaru import solve_with_optimaru

    return solve_with_optimaru


def solver_versions(methods: Iterable[str]) -> dict[str, SolverVersion]:
    native_solverforge = cargo_dependency_version(
        _SOLVER_DIR / "solverforge_nrp" / "Cargo.toml",
        "solverforge",
        runtime_distribution="solverforge-nrp",
        solver_config_path=(_SOLVER_DIR / "solverforge_nrp" / "solver.toml"),
    )
    resolvers = {
        "solverforge": native_solverforge,
        "solverforge-py": python_distribution_version(
            "solverforge",
            solver_config_path=_SOLVER_DIR / "solverforge_py.toml",
        ),
        "timefold": maven_property_version(
            _SOLVER_DIR / "timefold" / "pom.xml",
            "timefold.version",
            artifact=_SOLVER_DIR / "timefold" / "target" / "timefold-nrp.jar",
        ),
        "ortools": executable_version(
            _SOLVER_DIR / "ortools" / "target" / "employee_scheduling_ortools"
        ),
        "highs": python_distribution_version("highspy"),
        "optimaru": executable_version(
            _SOLVER_DIR / "optimaru" / "target" / "employee_scheduling_optimaru"
        ),
        **{variant: native_solverforge for variant in thread_variant_methods()},
    }
    return versions_for_solvers(methods, resolvers)


def create_solver(method: str, *, time_limit: int = 60) -> SolverFn:
    if method not in AVAILABLE_METHODS:
        raise ValueError(
            f"Unknown method '{method}'. Available: {', '.join(AVAILABLE_METHODS)}"
        )

    if method == "solverforge":
        return _load_solverforge()

    move_threads = thread_variant_count(method)
    if move_threads is not None:
        return partial(
            _load_solverforge(), move_threads=move_threads, solver_name=method
        )

    if method == "solverforge-py":
        return _load_solverforge_py()

    if method == "timefold":
        return _load_timefold()

    if method == "optimaru":
        return _load_optimaru()

    if method == "highs":
        from employee_scheduling_bench.solver.highs import solve_with_highs

        return solve_with_highs

    if method == "ortools":
        from employee_scheduling_bench.solver.ortools import solve_with_ortools

        return solve_with_ortools

    raise ValueError(f"Missing adapter for {method}")
