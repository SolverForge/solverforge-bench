#!/usr/bin/env python3.14
"""Display launcher for Make-driven benchmark runs.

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
    cleanup_journal,
    create_journal,
    write_journal_header,
)

RENDERER_STOP_SECONDS = 5.0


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
    env = dict(os.environ)
    if display_arg:
        env["BENCH_DISPLAY"] = display_arg
    if env.get("BENCH_DISPLAY_JOURNAL") or resolve_session_mode(display_arg) != "live":
        return _exit_code(_run_child(command, env))
    journal = None
    try:
        journal = create_journal()
        write_journal_header(journal, producer_pid=os.getpid())
        renderer = subprocess.Popen(
            renderer_argv(journal), env={**env, "PYTHONPATH": str(REPO_ROOT)}
        )
    except OSError:
        if journal:
            cleanup_journal(journal)
        print("warning: live display unavailable", file=sys.stderr)
        return _exit_code(_run_child(command, env))
    env["BENCH_DISPLAY_JOURNAL"] = str(journal.path)
    try:
        return _exit_code(_run_child(command, env))
    finally:
        # Only the outer owner knows when both nightly waves have returned.
        try:
            with journal.path.open("a", encoding="utf-8") as handle:
                print('{"type":"session_end"}', file=handle)
        except OSError:
            pass
        if not _wait_popen_exit(renderer, RENDERER_STOP_SECONDS):
            renderer.terminate()
            try:
                renderer.wait(timeout=2)
            except subprocess.TimeoutExpired:
                renderer.kill()
                renderer.wait()
        if renderer.returncode:
            from solverforge_bench.presentation.transport import JournalReader

            try:
                for event in JournalReader(journal.path).read_all():
                    for line in event.get("machine_lines", []):
                        print(line)
            except OSError:
                pass
        cleanup_journal(journal)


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
    display, rest = _pop_display(argv)
    if rest and rest[0] == "--":
        rest = rest[1:]
    if not rest:
        print(
            "usage: run_benchmark_display.py [--display MODE] -- CMD [ARGS...]",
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
