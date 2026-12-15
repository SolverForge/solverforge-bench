"""Solver-independent eligibility for cold worker results."""

import math
import time
from contextlib import contextmanager
from contextvars import ContextVar

_deadline: ContextVar[float | None] = ContextVar("worker_deadline", default=None)

POLICY = "wall-receipt-v1"
TRANSFER_SECONDS = 0.05


def cutoff_seconds(limit: int) -> float:
    return limit + TRANSFER_SECONDS


def exceeded(elapsed: float, limit: int) -> bool:
    return elapsed > cutoff_seconds(limit)


@contextmanager
def worker_deadline(deadline: float):
    token = _deadline.set(deadline)
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining_seconds(limit: int) -> float:
    deadline = _deadline.get()
    if deadline is None:
        return float(limit)
    return max(0.0, min(float(limit), deadline - time.monotonic()))


def whole_seconds(limit: int) -> int:
    # Positive integer-only interfaces cannot express a fractional final
    # second. Rounding the request never extends eligibility in the parent.
    return max(1, math.ceil(remaining_seconds(limit)))


def stop_at_deadline(limit: int):
    deadline = _deadline.get()
    if deadline is None:
        deadline = time.monotonic() + limit

    def stop(best_cost: float) -> bool:
        return time.monotonic() >= deadline

    return stop
