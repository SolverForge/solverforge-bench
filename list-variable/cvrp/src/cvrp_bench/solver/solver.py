from functools import partial
from pathlib import Path
from typing import Callable, Iterable

from cvrp_bench.domain.models import Instance
from solverforge_bench.model import SolverResult, SolverVersion
from solverforge_bench.solver_versions import (
    cargo_dependency_version,
    executable_version,
    maven_property_version,
    python_distribution_version,
    versions_for_solvers,
)
from solverforge_bench.thread_study import thread_variant_count, thread_variant_methods


AVAILABLE_METHODS = [
    "pyvrp",
    "ortools",
    "vroom",
    "timefold",
    "rustvrp",
    "pyhygese",
    "highs",
    "solverforge",
    "solverforge-py",
    "optimaru",
    *thread_variant_methods(),
]
DEFAULT_METHODS = [
    "pyvrp",
    "ortools",
    "timefold",
    "highs",
    "solverforge",
    "solverforge-py",
    "optimaru",
]


_SOLVER_DIR = Path(__file__).resolve().parent


def _load_rustvrp():
    from cvrp_bench.solver.rustvrp.rustvrp import solve_with_rustvrp

    return solve_with_rustvrp


def _load_timefold():
    from cvrp_bench.solver.timefold import solve_with_timefold

    return solve_with_timefold


def _load_solverforge():
    from cvrp_bench.solver.solverforge import solve_with_solverforge

    return solve_with_solverforge


def _load_solverforge_py():
    from cvrp_bench.solver.solverforge_py import solve_with_solverforge_py

    return solve_with_solverforge_py


# Type alias for solver functions
SolverFn = Callable[[Instance, int], SolverResult]


def solver_versions(methods: Iterable[str]) -> dict[str, SolverVersion]:
    native_solverforge = cargo_dependency_version(
        _SOLVER_DIR / "solverforge" / "Cargo.toml",
        "solverforge",
        runtime_distribution="solverforge-cvrp",
        solver_config_path=(_SOLVER_DIR / "solverforge" / "solver.toml"),
    )
    resolvers = {
        "pyvrp": python_distribution_version("pyvrp"),
        "ortools": executable_version(
            _SOLVER_DIR / "ortools" / "target" / "cvrp_ortools"
        ),
        "vroom": executable_version(_SOLVER_DIR / "vroom" / "target" / "cvrp_vroom"),
        "timefold": maven_property_version(
            _SOLVER_DIR / "timefold" / "pom.xml",
            "timefold.version",
            artifact=_SOLVER_DIR / "timefold" / "target" / "timefold-cvrp.jar",
        ),
        "rustvrp": cargo_dependency_version(
            _SOLVER_DIR / "rustvrp" / "Cargo.toml",
            "vrp-cli",
            runtime_paths=[_SOLVER_DIR / "rustvrp" / "target" / "cvrp_rustvrp"],
        ),
        "pyhygese": python_distribution_version("hygese"),
        "optimaru": executable_version(
            _SOLVER_DIR / "optimaru" / "target" / "cvrp_optimaru"
        ),
        "highs": python_distribution_version("highspy"),
        "solverforge": native_solverforge,
        "solverforge-py": python_distribution_version(
            "solverforge",
            solver_config_path=_SOLVER_DIR / "solverforge_py.toml",
        ),
        **{variant: native_solverforge for variant in thread_variant_methods()},
    }
    return versions_for_solvers(methods, resolvers)


def create_solver(method: str, *, time_limit: int = 60) -> SolverFn:
    """
    Factory function that returns a configured solver function.

    Args:
        method: One of 'pyvrp', 'ortools', 'vroom', 'timefold', 'rustvrp',
            'pyhygese', 'highs', 'solverforge', 'solverforge-py', 'optimaru'
        time_limit: Maximum solve time in seconds


    Returns:
        A function that takes a Instance and returns a Solution
    """

    if method not in AVAILABLE_METHODS:
        raise ValueError(
            f"Unknown method '{method}'. Available: {', '.join(AVAILABLE_METHODS)}"
        )

    if method == "rustvrp":
        return _load_rustvrp()

    if method == "timefold":
        return _load_timefold()

    if method == "solverforge":
        return _load_solverforge()

    move_threads = thread_variant_count(method)
    if move_threads is not None:
        return partial(
            _load_solverforge(), move_threads=move_threads, solver_name=method
        )

    if method == "solverforge-py":
        return _load_solverforge_py()

    if method == "highs":
        from cvrp_bench.solver.highs import solve_with_highs

        return solve_with_highs

    if method == "optimaru":
        from cvrp_bench.solver.optimaru import solve_with_optimaru

        return solve_with_optimaru

    if method == "ortools":
        from cvrp_bench.solver.ortools import solve_with_ortools

        return solve_with_ortools

    if method == "pyhygese":
        from cvrp_bench.solver.pyhygese import solve_with_pyhygese

        return solve_with_pyhygese

    if method == "pyvrp":
        from cvrp_bench.solver.pyvrp import solve_with_pyvrp

        return solve_with_pyvrp

    if method == "vroom":
        from cvrp_bench.solver.vroom import solve_with_vroom

        return solve_with_vroom

    raise ValueError(f"Missing adapter for {method}")
