import json
import subprocess
import sys
from pathlib import Path

from employee_scheduling_bench.domain.models import Assignment, Instance, Solution
from employee_scheduling_bench.solver.instance_json import serialize_instance
from solverforge_bench.budget import whole_seconds
from solverforge_bench.fair_start import (
    emit_fair_start_witness,
    make_fair_start_witness,
    solver_result,
    witness_from_native_output,
)
from solverforge_bench.model import SolverResult

_BINARY_PATH = Path(__file__).parent / "target" / "employee_scheduling_optimaru"


def solve_with_optimaru(instance: Instance, time_limit: int) -> SolverResult:
    """Solve with optimaru's employee-scheduling use case, built from its open-source sdist."""

    instance_json = serialize_instance(instance)
    witness = make_fair_start_witness(
        benchmark_name="employee-scheduling",
        solver="optimaru",
        planning_state="unassigned_scalar_variables",
        solver_input=instance_json,
    )
    emit_fair_start_witness(witness)
    if not _BINARY_PATH.exists():
        raise RuntimeError(
            "native optimaru solver is not built; "
            "run `make build-employee-scheduling-optimaru`"
        )

    result = subprocess.run(
        [str(_BINARY_PATH), str(whole_seconds(time_limit))],
        input=instance_json.encode(),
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
        benchmark_name="employee-scheduling",
        solver="optimaru",
        planning_state="unassigned_scalar_variables",
        solver_input=instance_json,
    )
    weekly = [
        [
            Assignment(
                nurse=a["nurse"],
                day=a["day"],
                shiftType=a["shiftType"],
                skill=a["skill"],
            )
            for a in week_assignments
        ]
        for week_assignments in output["assignments"]
    ]
    reported_cost = int(output["reported_cost"])
    fresh_cost = int(output["fresh_cost"])
    return solver_result(
        Solution(
            assignments=weekly,
            cost=fresh_cost,
            reported_cost=reported_cost,
            fresh_cost=fresh_cost,
            score_delta=reported_cost - fresh_cost,
            score_drift=output["reported_score"] != output["fresh_score"],
            solver_metadata={
                key: output[key]
                for key in ("reported_score", "fresh_score", "hard_violations")
            },
        ),
        witness,
    )
