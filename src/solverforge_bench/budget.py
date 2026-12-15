"""Solver-independent eligibility for cold worker results."""

POLICY = "wall-receipt-v1"
TRANSFER_SECONDS = 0.05


def cutoff_seconds(limit: int) -> float:
    return limit + TRANSFER_SECONDS


def exceeded(elapsed: float, limit: int) -> bool:
    return elapsed > cutoff_seconds(limit)
