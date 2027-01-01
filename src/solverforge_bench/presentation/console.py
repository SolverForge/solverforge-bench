"""Renderer lifecycle: how a display session is chosen and driven.

The benchmark producer never renders. A renderer process owns the terminal
during ``live`` mode; producers append events to the shared run journal and
stay nonblocking. If no renderer session exists, ``live`` degrades to the
plain reporter rather than animating inside the pinned benchmark process.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from solverforge_bench.presentation.display import (
    INTERACTIVE_MODES,
    console_stream_logging,
    default_show_solver_output,
    resolve_display_mode,
)
from solverforge_bench.presentation.plain import PlainReporter
from solverforge_bench.presentation.transport import EventPublisher, Journal

RENDERER_MODULE = "solverforge_bench.presentation"


def journal_from_env(env: dict[str, str] | None = None) -> Journal | None:
    """Journal configured by an outer launcher (Make nightly), when present."""

    env = env if env is not None else os.environ
    path = env.get("BENCH_DISPLAY_JOURNAL")
    if not path:
        return None
    journal_file = Path(path)
    return Journal(directory=journal_file.parent, path=journal_file)


def requested_mode(
    args_value: str | None, env: dict[str, str] | None = None
) -> str | None:
    env = env if env is not None else os.environ
    value = args_value or env.get("BENCH_DISPLAY")
    return value


def tty_state(
    *,
    stdout: object = None,
    stderr: object = None,
    env: dict[str, str] | None = None,
) -> dict[str, object]:
    """Snapshot the terminal capability inputs used for mode resolution."""

    env = env if env is not None else os.environ
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    return {
        "stdout_tty": bool(getattr(out, "isatty", lambda: False)()),
        "stderr_tty": bool(getattr(err, "isatty", lambda: False)()),
        "term": env.get("TERM"),
        "no_color": "NO_COLOR" in env,
    }


class DisplaySession:
    """The producer-side handle on the chosen presentation surface."""

    def __init__(
        self,
        mode: str,
        *,
        benchmark: str,
        journal: Journal | None,
    ) -> None:
        self.mode = mode
        self.benchmark = benchmark
        self.journal = journal
        self.reporter: PlainReporter | None = None
        self.publisher: EventPublisher | None = None
        if mode == "live" and journal is not None:
            try:
                self.publisher = EventPublisher(journal, benchmark=benchmark)
            except OSError:
                self.mode = "plain"
        if self.publisher is None and mode in {"plain", "live"}:
            # live without a renderer session degrades to plain, event-driven
            # output: never a refreshing thread inside the pinned producer.
            self.mode = "plain" if mode == "live" else mode
            self.reporter = PlainReporter()

    @property
    def renders(self) -> bool:
        return self.publisher is not None

    def send(self, event: dict[str, object]) -> None:
        if self.publisher is not None:
            self.publisher.send(event)
        if self.reporter is not None:
            self.reporter.send(event)

    def close(self, *, status: int, machine_lines: list[str]) -> None:
        if self.publisher is not None:
            self.publisher.close(status=status, machine_lines=machine_lines)
            self.publisher = None
        if self.reporter is not None:
            self.reporter.close()
            self.reporter = None


def renderer_argv(journal: Journal, producer_pid: int | None = None) -> list[str]:
    """Command line that starts a renderer for a journal."""

    argv = [
        sys.executable,
        "-m",
        RENDERER_MODULE,
        "--journal",
        str(journal.path),
        "--cleanup",
    ]
    if producer_pid:
        argv.extend(["--producer-pid", str(producer_pid)])
    return argv


def uses_console_stream_logging(mode: str) -> bool:
    return console_stream_logging(mode)


def interactive_mode(mode: str) -> bool:
    return mode in INTERACTIVE_MODES


def default_solver_mirroring(mode: str) -> bool:
    return default_show_solver_output(mode)


def resolve_session_mode(
    args_value: str | None,
    env: dict[str, str] | None = None,
    *,
    stdout: object = None,
    stderr: object = None,
) -> str:
    capability = tty_state(stdout=stdout, stderr=stderr, env=env)
    return resolve_display_mode(
        requested_mode(args_value, env),  # type: ignore[arg-type]
        stdout_tty=bool(capability["stdout_tty"]),
        stderr_tty=bool(capability["stderr_tty"]),
        term=str(capability["term"]),
        no_color=bool(capability["no_color"]),
    )


def io_module() -> object:
    """Exposed for tests that patch stream detection."""

    import io

    return io
