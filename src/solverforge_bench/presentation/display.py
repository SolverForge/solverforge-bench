"""Presentation display-mode selection.

Pure decision logic with no Rich imports so configuration and tests can use it
without pulling a renderer into scope.
"""

from __future__ import annotations

DISPLAY_MODES = ("auto", "live", "plain", "verbose", "quiet")

# Modes that own the terminal with human-facing output. In these modes the
# production log stream and raw solver mirroring stay out of the console.
INTERACTIVE_MODES = ("live", "plain", "quiet")

MACHINE_MODES = ("verbose",)


def resolve_display_mode(
    requested: str | None,
    *,
    stdout_tty: bool,
    stderr_tty: bool,
    term: str | None = None,
    no_color: bool = False,
) -> str:
    """Resolve the effective display mode.

    ``auto`` keeps today's machine-readable behavior on redirected streams and
    selects the live dashboard only on a capable interactive terminal. ``dumb``
    terminals and ``NO_COLOR`` downgrade to plain append-only output.
    """

    if requested == "auto" or requested is None:
        if not (stdout_tty and stderr_tty):
            return "verbose"
        if no_color or (term or "").lower() in {"dumb", ""}:
            return "plain"
        return "live"
    if requested not in DISPLAY_MODES:
        raise ValueError(
            "Unknown display mode: "
            f"{requested!r}. Available: {', '.join(DISPLAY_MODES)}"
        )
    if requested == "live":
        if not (stdout_tty and stderr_tty):
            return "verbose"
        if no_color or (term or "").lower() in {"dumb", ""}:
            return "plain"
    return requested


def console_stream_logging(mode: str) -> bool:
    """Whether production log records also stream to the console."""

    return mode in MACHINE_MODES


def default_show_solver_output(mode: str) -> bool:
    """Default solver-output mirroring for a display mode.

    Raw solver streams cannot share the terminal with the live dashboard or the
    plain reporter, so they default to files-only there. Explicit CLI or TOML
    settings win over this default; callers must check ``is None`` first.
    """

    return mode in MACHINE_MODES
