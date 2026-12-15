import json

import solverforge_cvrp

from cvrp_bench.domain.models import Instance, Solution
from solverforge_bench.budget import whole_seconds
from solverforge_bench.fair_start import (
    emit_fair_start_witness,
    make_fair_start_witness,
    solver_result,
    witness_from_native_output,
)
from solverforge_bench.model import SolverResult
from solverforge_bench.solverforge_failures import classify_solverforge_failure


def solve_with_solverforge(
    instance: Instance,
    time_limit: int,
    *,
    move_threads: int = 1,
    solver_name: str = "solverforge",
) -> SolverResult:
    """
    Solve the CVRP using the SolverForge CVRP list-variable runtime.

    The Rust crate keeps the benchmark-facing contract thin:
      - Hard: every customer must be assigned exactly once and every route must
        respect vehicle capacity
      - Soft: minimise total rounded travel distance

    Search policy lives in the embedded `solver.toml`, and the Python-provided
    time limit is applied through the model's config provider. `move_threads`
    sets the local-search evaluator count; the thread-study variants pass it
    with their own `solver_name`.
    """
    # 1 transform: build input matching the Rust InstanceInput struct.
    # distance_matrix is pre-rounded to match round(instance.edge_weight[i][j])
    # as used by every other solver (pyvrp, ortools, vroom, pyhygese, timefold).
    instance_json = json.dumps(
        {
            "dimension": instance.dimension,
            "capacity": instance.capacity,
            "demand": instance.demand.tolist(),
            "depot": int(instance.depot[0]),
            "distance_matrix": instance.edge_weight.round().astype(int).tolist(),
        }
    )

    # 2 solve
    witness = make_fair_start_witness(
        benchmark_name="cvrp",
        solver=solver_name,
        planning_state="empty_list_variables",
        solver_input=instance_json,
    )
    emit_fair_start_witness(witness)
    try:
        result_json = solverforge_cvrp.solve_cvrp(
            instance_json, whole_seconds(time_limit), move_threads
        )
    except Exception as exc:
        classified = classify_solverforge_failure(
            exc,
            solver_name="SolverForge Rust",
        )
        if classified is not None:
            raise classified from exc
        raise

    # 3 transform: routes are already depot-excluded lists of customer indices
    result = json.loads(result_json)
    witness = witness_from_native_output(
        result,
        benchmark_name="cvrp",
        solver=solver_name,
        planning_state="empty_list_variables",
        solver_input=instance_json,
    )
    return solver_result(
        Solution(
            routes=result["routes"],
            cost=result["cost"],
            solver_metadata={
                "solverforge_telemetry": result.get("solverforge_telemetry")
            },
        ),
        witness,
    )
