#!/usr/bin/env python3.14
"""Display launcher for Make-driven benchmark runs.

Subcommands:

``start-renderer``
    Start a renderer process for a live session and print the journal path to
    stdout. Prints nothing (exit 0) when the display mode is not live, so
    recipes can branch on the output. Terminal capability is judged from
    stderr, because this subcommand's stdout is a command-substitution pipe
    inside recipes.

``stop-renderer --journal PATH``
    Wait for the renderer of that journal to finalize; kill it if it hangs.

``-- CMD [ARGS...]``
    Run CMD; when the display mode is live, start a renderer first, write the
    journal header (anchoring renderer liveness on this launcher), and hand
    the journal to CMD through ``BENCH_DISPLAY_JOURNAL``. Only the launcher's
    own ``--display`` flag is consumed; everything after ``--`` reaches the
    command verbatim. The command's exit status is propagated: regular codes
    unchanged, death by signal as ``128 + signum``. On Ctrl+C the launcher
    forwards SIGINT to the child and waits for it to shut down (the runner's
    own containment and CSV/PostgreSQL teardown still run); it never kills
    the child.

The renderer is never pinned: the launcher runs outside the benchmark's
``taskset`` wrapper, so dashboard refreshes never compete with a solver for
its core.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(REPO_ROOT := Path(__file__).resolve().parents[1] / "src"))

from solverforge_bench.presentation.console import (  # noqa: E402
    renderer_argv,
    resolve_session_mode,
)
from solverforge_bench.presentation.transport import (  # noqa: E402
    Journal,
    create_journal,
    write_journal_header,
)

RENDERER_STOP_SECONDS = 120.0
RENDERER_PID_FILE = "renderer.pid"


def _start_renderer_process(journal: Journal, *, to_tty: bool) -> subprocess.Popen:
    argv = renderer_argv(journal)
    argv.append("--cleanup")
    stdout = stderr = None
    if to_tty:
        # Under command substitution the launcher's stdout is a pipe; the
        # renderer must draw on the terminal, not into the captured pipe.
        try:
            tty = os.open("/dev/tty", os.O_WRONLY)
            stdout = tty
            stderr = tty
        except OSError:
            pass
    return subprocess.Popen(argv, stdout=stdout, stderr=stderr)


def _resolve_for_renderer(display_arg: str | None) -> str:
    """Resolve the display mode from the terminal, not from stdout.

    ``start-renderer`` runs inside ``$(...)`` in Make recipes, so its stdout
    is a pipe and would always resolve to verbose; stderr is still the
    terminal in that context.
    """

    stderr_tty = bool(getattr(sys.stderr, "isatty", lambda: False)())
    return resolve_session_mode(
        display_arg,
        None,
        stdout=stderr_tty,
        stderr=stderr_tty,
    )


def start_renderer(display_arg: str | None) -> int:
    mode = _resolve_for_renderer(display_arg)
    if mode != "live":
        return 0
    journal = create_journal()
    write_journal_header(journal, producer_pid=os.getppid())
    process = _start_renderer_process(journal, to_tty=True)
    time.sleep(0.3)
    if process.poll() is not None:
        print(
            f"renderer failed to start (exit {process.returncode})",
            file=sys.stderr,
        )
        return 1
    (journal.directory / RENDERER_PID_FILE).write_text(
        str(process.pid), encoding="utf-8"
    )
    print(journal.path)
    return 0


def stop_renderer(journal_path: str) -> int:
    journal_file = Path(journal_path)
    pid_file = journal_file.parent / RENDERER_PID_FILE
    if not pid_file.exists():
        return 0
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except ValueError:
        return 0
    # The renderer is not this process's child (kill(pid, 0) cannot detect a
    # zombie here), so pid probing is correct for this path.
    deadline = time.monotonic() + RENDERER_STOP_SECONDS
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return 0
        except PermissionError:
            break
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return 0
    time.sleep(5.0)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return 0


def _wait_popen_exit(process: subprocess.Popen, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return True
        time.sleep(0.1)
    return False


def _exit_code(returncode: int) -> int:
    """Propagate death-by-signal as the conventional ``128 + signum``."""

    if returncode < 0:
        return 128 + (-returncode)
    return returncode


def run_with_display(display_arg: str | None, command: list[str]) -> int:
    mode = resolve_session_mode(display_arg)
    if mode != "live":
        return _exit_code(_run_child(command))
    journal = create_journal()
    # Header anchors renderer liveness on this launcher: if the launcher dies
    # without a producer_exit sentinel, the renderer still finalizes.
    write_journal_header(journal, producer_pid=os.getpid())
    renderer = _start_renderer_process(journal, to_tty=False)
    env = dict(os.environ)
    env["BENCH_DISPLAY_JOURNAL"] = str(journal.path)
    returncode = _run_child(command, env=env)
    exited = _wait_popen_exit(renderer, RENDERER_STOP_SECONDS)
    if not exited:
        try:
            renderer.terminate()
            renderer.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            renderer.kill()
    return _exit_code(returncode)


def _run_child(command: list[str], env: dict[str, str] | None = None) -> int:
    """Run the benchmark command, forwarding SIGINT and waiting patiently.

    ``subprocess.run`` kills the child 0.25 s after the launcher itself sees
    Ctrl+C, which would SIGKILL the runner mid-teardown and orphan pinned
    solver workers. Forward SIGINT instead and wait: the runner's own
    interrupted-run path (CSV/PostgreSQL teardown, producer_exit sentinel)
    then completes normally.
    """

    process = subprocess.Popen(command, env=env)
    interrupted = False
    while True:
        try:
            returncode = process.wait()
            break
        except KeyboardInterrupt:
            interrupted = True
            try:
                process.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
    if interrupted:
        print("interrupted", file=sys.stderr)
    return returncode


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "start-renderer":
        return start_renderer(_pop_display(argv[1:])[1])
    if argv and argv[0] == "stop-renderer":
        journal = None
        rest = argv[1:]
        while rest:
            value = rest.pop(0)
            if value == "--journal":
                journal = rest.pop(0)
        if not journal:
            print("stop-renderer requires --journal PATH", file=sys.stderr)
            return 2
        return stop_renderer(journal)
    display, rest = _pop_display(argv)
    if rest and rest[0] == "--":
        rest = rest[1:]
    if not rest:
        print(
            "usage: run_benchmark_display.py [--display MODE] -- CMD [ARGS...]",
            file=sys.stderr,
        )
        print("       run_benchmark_display.py start-renderer", file=sys.stderr)
        print(
            "       run_benchmark_display.py stop-renderer --journal PATH",
            file=sys.stderr,
        )
        return 2
    return run_with_display(display, rest)


def _pop_display(argv: list[str]) -> tuple[str | None, list[str]]:
    """Strip the launcher's ``--display`` flag, stopping at ``--``.

    Everything after ``--`` belongs to the child command; ``BENCH_ARGS`` may
    legitimately carry the harness's own ``--display`` flag.
    """

    display = os.environ.get("BENCH_DISPLAY")
    rest: list[str] = []
    index = 0
    while index < len(argv):
        value = argv[index]
        if value == "--":
            rest.extend(argv[index:])
            break
        if value == "--display":
            index += 1
            if index < len(argv):
                display = argv[index]
            index += 1
            continue
        if value.startswith("--display="):
            display = value.split("=", 1)[1]
            index += 1
            continue
        rest.append(value)
        index += 1
    return display, rest


if __name__ == "__main__":
    sys.exit(main())
