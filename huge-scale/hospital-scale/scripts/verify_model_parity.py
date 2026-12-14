#!/usr/bin/env python3
"""Verify every hospital-scale solver model encodes the validator's ruleset.

The SolverForge and Timefold models must name the same nine constraints and
carry the same weight constants as the benchmark validator. The OR-Tools CP-SAT
model states the hard rules as constraints, so it carries only the rest and
preference constants, which must match the validator's. All three models read
the candidate domain from the shared ``skill_candidates`` document instead of
deriving their own.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from hospital_scale_bench import validation

SOLVER_DIR = (
    Path(__file__).resolve().parents[1] / "src" / "hospital_scale_bench" / "solver"
)
RUST_CONSTRAINTS = SOLVER_DIR / "solverforge_hospital" / "src" / "constraints.rs"
RUST_ADAPTER = SOLVER_DIR / "solverforge_hospital" / "src" / "adapter.rs"
JAVA_ROOT = (
    SOLVER_DIR
    / "timefold"
    / "src"
    / "main"
    / "java"
    / "com"
    / "solverforgebench"
    / "hospital"
)
JAVA_CONSTRAINTS = JAVA_ROOT / "HospitalConstraintProvider.java"
JAVA_MAIN = JAVA_ROOT / "Main.java"
ORTOOLS_MAIN = SOLVER_DIR / "ortools" / "main.cc"
OPTIMARU_MAIN = SOLVER_DIR / "optimaru" / "main.cpp"

CONSTRAINTS = {
    "assigned_shift",
    "required_skill",
    "overlapping_shift",
    "minimum_rest",
    "one_shift_per_day",
    "unavailable_employee",
    "undesired_day",
    "desired_day",
    "balance_assignments",
}
OPTIMARU_WEIGHTS = {
    "kMinimumRestMinutes": validation.MINIMUM_REST_MINUTES,
    "kRequiredSkillHard": 10,
    "kStructuralMinuteHard": 20,
    "kOneShiftPerDayHard": 20,
    "kPreferenceSoft": validation.PREFERENCE_WEIGHT,
}
# The optimaru assembly: one component per ruleset constraint, in this order
# (assigned_shift, required_skill, overlapping_shift, minimum_rest,
# one_shift_per_day, unavailable_employee, undesired_day, desired_day,
# balance_assignments).
OPTIMARU_ASSEMBLY = (
    ".emplace<es::UnassignedShiftsCost>(1.0)",
    ".emplace<RequiredSkill>(data)",
    ".emplace<es::ShiftOverlapCost>(kStructuralMinuteHard)",
    ".emplace<es::MinRestCost>(kStructuralMinuteHard, kMinimumRestMinutes)",
    ".emplace<OneShiftPerTouchedDay>(data)",
    ".emplace<UnavailableMinutes>(data)",
    ".emplace<UndesiredDays>(data)",
    ".emplace<DesiredDays>(data)",
    ".emplace<SquaredShiftCount>()",
)
ORTOOLS_WEIGHTS = {
    "MINIMUM_REST_MINUTES": validation.MINIMUM_REST_MINUTES,
    "PREFERENCE_SOFT": validation.PREFERENCE_WEIGHT,
}
WEIGHTS = {
    "ASSIGNED_SHIFT_HARD": 1,
    "REQUIRED_SKILL_HARD": 10,
    "STRUCTURAL_MINUTE_HARD": 20,
    "ONE_SHIFT_PER_DAY_HARD": 20,
    "MINIMUM_REST_MINUTES": validation.MINIMUM_REST_MINUTES,
    "PREFERENCE_SOFT": validation.PREFERENCE_WEIGHT,
}


def rust_constants(text: str) -> dict[str, int]:
    return {
        name: int(value.replace("_", ""))
        for name, value in re.findall(r"const (\w+): i64 = ([\d_]+);", text)
    }


def cpp_constants(text: str) -> dict[str, int]:
    return {
        name: int(value.replace("'", ""))
        for name, value in re.findall(r"constexpr int64_t ([A-Z_]+) = ([\d']+);", text)
        if name in ORTOOLS_WEIGHTS
    }


def optimaru_constants(text: str) -> dict[str, int]:
    return {
        name: int(float(value))
        for name, value in re.findall(
            r"constexpr (?:double|std::int64_t) (k[A-Za-z]+) = ([\d.]+);", text
        )
        if name in OPTIMARU_WEIGHTS
    }


def java_constants(text: str) -> dict[str, int]:
    return {
        name: int(value)
        for name, value in re.findall(r"static final long (\w+) = (\d+)L;", text)
    }


def main() -> int:
    errors: list[str] = []
    rust = RUST_CONSTRAINTS.read_text(encoding="utf-8")
    java = JAVA_CONSTRAINTS.read_text(encoding="utf-8")

    for label, names in (
        ("SolverForge", set(re.findall(r'\.named\("(\w+)"\)', rust))),
        ("Timefold", set(re.findall(r'\.asConstraint\("(\w+)"\)', java))),
    ):
        if names != CONSTRAINTS:
            errors.append(
                f"{label} constraints differ: missing {sorted(CONSTRAINTS - names)}, "
                f"extra {sorted(names - CONSTRAINTS)}"
            )

    for label, constants in (
        ("SolverForge", rust_constants(rust)),
        ("Timefold", java_constants(java)),
    ):
        if constants != WEIGHTS:
            errors.append(f"{label} weights {constants} differ from {WEIGHTS}")

    ortools = ORTOOLS_MAIN.read_text(encoding="utf-8")
    if cpp_constants(ortools) != ORTOOLS_WEIGHTS:
        errors.append(
            f"OR-Tools weights {cpp_constants(ortools)} differ from {ORTOOLS_WEIGHTS}"
        )
    if 'root.at("skill_candidates")' not in ortools:
        errors.append("OR-Tools adapter must read the shared skill_candidates domain")

    optimaru = OPTIMARU_MAIN.read_text(encoding="utf-8")
    if optimaru_constants(optimaru) != OPTIMARU_WEIGHTS:
        errors.append(
            f"optimaru weights {optimaru_constants(optimaru)} differ from {OPTIMARU_WEIGHTS}"
        )
    position = -1
    for component in OPTIMARU_ASSEMBLY:
        found = optimaru.find(component)
        if found <= position:
            errors.append(f"optimaru assembly must contain, in order: {component}")
        position = max(position, found)

    if "skill_candidates" not in RUST_ADAPTER.read_text(encoding="utf-8"):
        errors.append(
            "SolverForge adapter must read the shared skill_candidates domain"
        )
    if "skill_candidates" not in JAVA_MAIN.read_text(encoding="utf-8"):
        errors.append("Timefold adapter must read the shared skill_candidates domain")

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(
        "hospital-scale model parity passed: 9 constraints, identical weights, "
        "OR-Tools rest and preference constants, optimaru assembly"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
