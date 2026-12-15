import json
import subprocess
import sys
from pathlib import Path

from hospital_scale_bench.domain.models import Instance
from hospital_scale_bench.solver.instance_json import serialize_instance
from hospital_scale_bench.solver.output import solution_from_native
from solverforge_bench.budget import whole_seconds
from solverforge_bench.fair_start import (
    emit_fair_start_witness,
    make_fair_start_witness,
    solver_result,
    witness_from_native_output,
)
from solverforge_bench.model import SolverResult

_BINARY_PATH = Path(__file__).parent / "target" / "hospital_scale_optimaru"
BENCHMARK_NAME = "hospital-scale"


def solve_with_optimaru(instance: Instance, time_limit: int) -> SolverResult:
    """Solve with optimaru's employee-scheduling use case, built from its open-source sdist."""

    instance_json = serialize_instance(instance)
    witness = make_fair_start_witness(
        benchmark_name=BENCHMARK_NAME,
        solver="optimaru",
        planning_state="external_solver_model",
        solver_input=instance_json,
    )
    emit_fair_start_witness(witness)
    if not _BINARY_PATH.exists():
        raise RuntimeError(
            "native optimaru solver is not built; run `make build-hospital-scale-optimaru`"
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
        benchmark_name=BENCHMARK_NAME,
        solver="optimaru",
        planning_state="external_solver_model",
        solver_input=instance_json,
    )
    solver_metadata = {
        key: value
        for key, value in output.items()
        if key not in {"assignments", "fair_start_witness"}
    }
    return solver_result(
        solution_from_native(
            instance,
            output,
            solver_label="optimaru",
            solver_metadata=solver_metadata,
        ),
        witness,
    )
