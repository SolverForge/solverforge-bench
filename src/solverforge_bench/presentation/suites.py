"""Presentation suite metadata: titles, objectives and supported columns.

One shared rendering engine; each suite speaks its own problem language through
this registry. Only fields the framework substantiates may be displayed; the
registry declares which those are per suite.
"""

from __future__ import annotations

from dataclasses import dataclass

CATALOG_SUITES = frozenset({"cvrp", "employee-scheduling", "job-shop-scheduling"})
HUGE_SCALE_SUITES = frozenset({"hospital-scale", "delivery-scale"})


@dataclass(frozen=True)
class SuitePresentation:
    name: str
    title: str
    objective: str
    # Columns the framework substantiates for this suite's comparison table.
    columns: tuple[str, ...]
    # Whether the suite carries an official reference cost for gap columns.
    has_reference: bool


REGISTRY: dict[str, SuitePresentation] = {
    "cvrp": SuitePresentation(
        name="cvrp",
        title="Capacitated Vehicle Routing",
        objective="Cost",
        columns=("cost", "gap", "actual"),
        has_reference=True,
    ),
    "employee-scheduling": SuitePresentation(
        name="employee-scheduling",
        title="Nurse Rostering",
        objective="Penalty",
        columns=("cost", "gap", "actual"),
        has_reference=True,
    ),
    "job-shop-scheduling": SuitePresentation(
        name="job-shop-scheduling",
        title="Job-Shop Scheduling",
        objective="Makespan",
        columns=("cost", "gap", "actual"),
        has_reference=True,
    ),
    "hospital-scale": SuitePresentation(
        name="hospital-scale",
        title="Hospital Scale",
        objective="Soft cost",
        columns=("cost", "actual"),
        has_reference=False,
    ),
    "delivery-scale": SuitePresentation(
        name="delivery-scale",
        title="Delivery Scale",
        objective="Cost",
        columns=("cost", "actual"),
        has_reference=False,
    ),
}

FALLBACK = SuitePresentation(
    name="unknown",
    title="Benchmark",
    objective="Cost",
    columns=("cost", "actual"),
    has_reference=False,
)


def presentation_for(benchmark: str) -> SuitePresentation:
    return REGISTRY.get(benchmark, FALLBACK)


def is_huge_scale(benchmark: str) -> bool:
    return benchmark in HUGE_SCALE_SUITES


def is_catalog_suite(benchmark: str) -> bool:
    return benchmark in CATALOG_SUITES
