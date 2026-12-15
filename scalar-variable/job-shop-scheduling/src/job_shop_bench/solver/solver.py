from __future__ import annotations

from pathlib import Path
from typing import Callable

from job_shop_bench.domain.models import JobShopInstance
from solverforge_bench.model import SolverResult, SolverVersion
from solverforge_bench.solver_versions import (
    cargo_dependency_version,
    executable_version,
    maven_property_version,
    python_distribution_version,
    versions_for_solvers,
)

AVAILABLE_METHODS = [
    "solverforge",
    "solverforge-py",
    "timefold",
    "ortools",
    "highs",
    "optimaru",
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


def create_solver(
    method: str, time_limit: int
) -> Callable[[JobShopInstance, int], SolverResult]:
    if method not in AVAILABLE_METHODS:
        raise ValueError(
            f"Unknown method '{method}'. Available: {', '.join(AVAILABLE_METHODS)}"
        )

    if method == "solverforge":
        from job_shop_bench.solver.solverforge import solve_with_solverforge

        return solve_with_solverforge

    if method == "solverforge-py":
        from job_shop_bench.solver.solverforge_py import solve_with_solverforge_py

        return solve_with_solverforge_py

    if method == "timefold":
        from job_shop_bench.solver.timefold import solve_with_timefold

        return solve_with_timefold

    if method == "highs":
        from job_shop_bench.solver.highs import solve_with_highs

        return solve_with_highs

    if method == "ortools":
        from job_shop_bench.solver.ortools import solve_with_ortools

        return solve_with_ortools

    if method == "optimaru":
        from job_shop_bench.solver.optimaru import solve_with_optimaru

        return solve_with_optimaru

    raise ValueError(f"Missing adapter for {method}")


def solver_versions(solvers: list[str]) -> dict[str, SolverVersion]:
    resolvers = {
        "solverforge": cargo_dependency_version(
            _SOLVER_DIR / "solverforge_jssp" / "Cargo.toml",
            "solverforge",
            runtime_distribution="solverforge-jssp",
            solver_config_path=(_SOLVER_DIR / "solverforge_jssp" / "solver.toml"),
        ),
        "solverforge-py": python_distribution_version(
            "solverforge",
            solver_config_path=_SOLVER_DIR / "solverforge_py.toml",
        ),
        "timefold": maven_property_version(
            _SOLVER_DIR / "timefold" / "pom.xml",
            "timefold.version",
            artifact=_SOLVER_DIR / "timefold" / "target" / "timefold-jssp.jar",
        ),
        "ortools": executable_version(
            _SOLVER_DIR / "ortools" / "target" / "job_shop_scheduling_ortools"
        ),
        "highs": python_distribution_version("highspy"),
        "optimaru": executable_version(
            _SOLVER_DIR / "optimaru" / "target" / "job_shop_scheduling_optimaru"
        ),
    }
    return versions_for_solvers(solvers, resolvers)
