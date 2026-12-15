import json
import subprocess
import sys
from pathlib import Path

from cvrp_bench.domain.models import Instance, Solution
from solverforge_bench.budget import whole_seconds
from solverforge_bench.fair_start import (
    emit_fair_start_witness,
    make_fair_start_witness,
    solver_result,
    witness_from_native_output,
)
from solverforge_bench.model import SolverResult

_BINARY_PATH = Path(__file__).parent / "target" / "cvrp_optimaru"


def solve_with_optimaru(instance: Instance, time_limit: int) -> SolverResult:
    """Solve with optimaru's vehicle-routing use case, built from its open-source sdist.

    The native binary builds the plan the way optimaru's own CVRPLIB harness
    does and solves it with the engine's default configuration on one worker.
    """
    payload = {
        "capacity": int(instance.capacity),
        "demand": [int(value) for value in instance.demand.tolist()],
        "edge_weight": [
            [round(float(value)) for value in row]
            for row in instance.edge_weight.tolist()
        ],
        "node_coord": [
            [float(value) for value in point] for point in instance.node_coord.tolist()
        ],
    }
    witness = make_fair_start_witness(
        benchmark_name="cvrp",
        solver="optimaru",
        planning_state="external_solver_model",
        solver_input=payload,
    )
    emit_fair_start_witness(witness)
    if not _BINARY_PATH.exists():
        raise RuntimeError(
            "native optimaru solver is not built; run `make build-cvrp-optimaru`"
        )

    result = subprocess.run(
        [str(_BINARY_PATH), str(whole_seconds(time_limit))],
        input=json.dumps(payload).encode(),
        capture_output=True,
    )
    stderr = result.stderr.decode()
    if result.returncode != 0:
        raise RuntimeError(
            f"native optimaru solver failed (exit {result.returncode}):\n{stderr}"
        )
    if stderr:
        print(stderr, file=sys.stderr, end="")

    output = json.loads(result.stdout)
    witness = witness_from_native_output(
        output,
        benchmark_name="cvrp",
        solver="optimaru",
        planning_state="external_solver_model",
        solver_input=payload,
    )
    solver_metadata = {
        key: output[key] for key in ("score", "feasible", "unassigned", "fleet")
    }
    return solver_result(
        Solution(
            cost=int(output["cost"]),
            routes=output["routes"],
            solver_metadata=solver_metadata,
        ),
        witness,
    )
