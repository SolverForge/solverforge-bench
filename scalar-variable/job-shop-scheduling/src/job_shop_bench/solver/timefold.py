from __future__ import annotations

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

_JAR_PATH = Path(__file__).parent / "timefold" / "target" / "timefold-jssp.jar"
# Main.NO_SOLUTION_EXIT_CODE: no complete schedule within the time limit.
_NO_SOLUTION_EXIT_CODE = 3


def solve_with_timefold(instance: JobShopInstance, time_limit: int) -> SolverResult:
    instance_json = serialize_instance(instance)
    witness = make_fair_start_witness(
        benchmark_name="job-shop-scheduling",
        solver="timefold",
        planning_state="empty_list_variables",
        solver_input=instance_json,
    )
    emit_fair_start_witness(witness)
    result = subprocess.run(
        ["java", "-jar", str(_JAR_PATH), str(whole_seconds(time_limit))],
        input=instance_json.encode(),
        capture_output=True,
    )
    stderr = result.stderr.decode()
    if result.returncode == _NO_SOLUTION_EXIT_CODE:
        raise NoSolutionFoundError(
            f"timefold returned no complete JSSP schedule within the time limit:\n{stderr}",
            termination_status="no_incumbent",
        )
    if result.returncode != 0:
        raise RuntimeError(
            f"timefold solver failed (exit {result.returncode}):\n" f"{stderr}"
        )
    if stderr:
        print(stderr, file=sys.stderr, end="")

    output = json.loads(result.stdout)
    witness = witness_from_native_output(
        output,
        benchmark_name="job-shop-scheduling",
        solver="timefold",
        planning_state="empty_list_variables",
        solver_input=instance_json,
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
