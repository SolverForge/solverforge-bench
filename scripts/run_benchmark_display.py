#!/usr/bin/env python3.14
"""Display launcher for Make-driven benchmark runs.

Subcommands:

``start-renderer``
    Start a renderer process for a live session and print the journal path to
    stdout. Prints nothing (exit 0) when the display mode is not live, so
    recipes can branch on the output.

``stop-renderer --journal PATH``
    Wait for the renderer of that journal to finalize; kill it if it hangs.

``-- CMD [ARGS...]``
    Run CMD; when the display mode is live, start a renderer first and hand
    the journal to CMD through ``BENCH_DISPLAY_JOURNAL``. The command's exit
    status is propagated unchanged. The renderer is never pinned: the launcher
    runs outside the benchmark's ``taskset`` wrapper, so dashboard refreshes
    never compete with a solver for its core.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solverforge_bench.presentation.console import (  # noqa: E402
    renderer_argv,
    resolve_session_mode,
)
from solverforge_bench.presentation.transport import (
    Journal,
    create_journal,
)  # noqa: E402

RENDERER_WAIT_SECONDS = 10.0
RENDERER_STOP_SECONDS = 120.0
RENDERER_PID_FILE = "renderer.pid"


def _start_renderer_process(journal: Journal) -> subprocess.Popen:
    argv = renderer_argv(journal)
    argv.append("--cleanup")
    return subprocess.Popen(argv)


def _wait_for_pid_exit(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return True
        time.sleep(0.1)
    return False


def start_renderer(display_arg: str | None) -> int:
    mode = resolve_session_mode(display_arg)
    if mode != "live":
        return 0
    journal = create_journal()
    process = _start_renderer_process(journal)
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
    if _wait_for_pid_exit(pid, RENDERER_STOP_SECONDS):
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return 0
    if not _wait_for_pid_exit(pid, 5.0):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return 0


def run_with_display(display_arg: str | None, command: list[str]) -> int:
    mode = resolve_session_mode(display_arg)
    if mode != "live":
        return subprocess.run(command, check=False).returncode
    journal = create_journal()
    renderer = _start_renderer_process(journal)
    env = dict(os.environ)
    env["BENCH_DISPLAY_JOURNAL"] = str(journal.path)
    try:
        result = subprocess.run(command, check=False, env=env)
    except KeyboardInterrupt:
        result_returncode = 130
    else:
        result_returncode = result.returncode
    exited = _wait_for_pid_exit(renderer.pid, RENDERER_STOP_SECONDS)
    if not exited:
        try:
            renderer.terminate()
            renderer.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            renderer.kill()
        if renderer.poll() is None:
            renderer.kill()
    return result_returncode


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
    display = os.environ.get("BENCH_DISPLAY")
    rest: list[str] = []
    index = 0
    while index < len(argv):
        value = argv[index]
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
