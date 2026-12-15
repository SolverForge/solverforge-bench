import json
import subprocess
import sys
from pathlib import Path

from job_shop_bench.domain.models import (
    JobShopInstance,
    ScheduledOperation,
    Solution,
)
from job_shop_bench.solver.instance_json import serialize_instance
from solverforge_bench.budget import whole_seconds
from solverforge_bench.fair_start import (
    emit_fair_start_witness,
    make_fair_start_witness,
    solver_result,
    witness_from_native_output,
)
from solverforge_bench.model import NoSolutionFoundError, SolverResult

_BINARY_PATH = Path(__file__).parent / "target" / "job_shop_scheduling_optimaru"


def solve_with_optimaru(instance: JobShopInstance, time_limit: int) -> SolverResult:
    """Solve with a job-shop model on the optimaru engine, built from its open-source sdist."""

    instance_json = serialize_instance(instance)
    witness = make_fair_start_witness(
        benchmark_name="job-shop-scheduling",
        solver="optimaru",
        planning_state="empty_list_variables",
        solver_input=instance_json,
    )
    emit_fair_start_witness(witness)
    if not _BINARY_PATH.exists():
        raise RuntimeError(
            "native optimaru solver is not built; "
            "run `make build-job-shop-scheduling-optimaru`"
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
        benchmark_name="job-shop-scheduling",
        solver="optimaru",
        planning_state="empty_list_variables",
        solver_input=instance_json,
    )
    if not output["feasible"]:
        raise NoSolutionFoundError(
            "optimaru returned no complete JSSP schedule within the time limit "
            f"({output['hard_violations']} hard violations)",
            termination_status="no_incumbent",
        )
    return solver_result(
        Solution(
            operations=[
                ScheduledOperation(
                    job_id=op["job_id"],
                    op_index=op["op_index"],
                    machine_id=op["machine_id"],
                    start=op["start"],
                    duration=op["duration"],
                )
                for op in output["operations"]
            ],
            reported_makespan=output["reported_makespan"],
        ),
        witness,
    )
