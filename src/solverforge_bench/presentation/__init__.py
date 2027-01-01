"""Terminal presentation layer for the shared benchmark harness.

This package is a consumer of benchmark state. It never owns orchestration,
timing policy, watchdog policy, CSV policy, TOML configuration policy, solver
output capture policy, or PostgreSQL persistence policy. Those live in the
shared framework modules; presentation reads typed events projected from them.
"""

from solverforge_bench.presentation.display import (
    DISPLAY_MODES,
    resolve_display_mode,
)

__all__ = ["DISPLAY_MODES", "resolve_display_mode"]
