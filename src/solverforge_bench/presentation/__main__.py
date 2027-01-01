"""Renderer process entry point: ``python -m solverforge_bench.presentation``.

Owns the terminal during live mode. Polls the run journal, refreshes the
dashboard, reconciles the final summary from the complete journal, prints the
producer's machine tail verbatim, and removes the private journal directory on
a clean exit. A producer crash never wedges the terminal: liveness is decided
by the producer's pid, and the renderer always finalizes.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from rich.console import Console
from rich.live import Live
from rich.text import Text

from solverforge_bench.presentation.dashboard import (
    render_dashboard,
    set_render_hints,
)
from solverforge_bench.presentation.state import RunState
from solverforge_bench.presentation.summary import (
    render_run_summary,
)
from solverforge_bench.presentation.theme import build_theme
from solverforge_bench.presentation.transport import (
    Journal,
    JournalReader,
    cleanup_journal,
)

POLL_SECONDS = 0.25


def _pid_alive(pid: int | None) -> bool:
    if pid is None:
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (TypeError, ValueError):
        return True
    return True


def _waiting_frame() -> Text:
    text = Text()
    text.append("SolverForge Bench", style="brand")
    text.append("  ·  waiting for benchmark events…", style="muted")
    return text


def run_renderer(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SolverForge bench renderer.")
    parser.add_argument("--journal", type=str, required=True)
    parser.add_argument("--producer-pid", type=int, default=None)
    parser.add_argument("--cleanup", action="store_true")
    args = parser.parse_args(argv)

    journal_file = Path(args.journal)
    reader = JournalReader(journal_file)
    live_state = RunState()
    final_state = RunState()
    console = Console(highlight=False, emoji=False, theme=build_theme())
    live = Live(_waiting_frame(), console=console, auto_refresh=False, transient=True)
    started = False
    try:
        while True:
            events = reader.poll()
            for event in events:
                live_state.apply(event)
            if any(event.get("type") == "session_end" for event in events):
                break
            if live_state.anchor_pids:
                if not any(map(_pid_alive, live_state.anchor_pids)):
                    break
            elif live_state.producers_all_exited() or not _pid_alive(args.producer_pid):
                break
            elif live_state.producer_pids and not any(
                map(_pid_alive, live_state.producer_pids - live_state.exited_pids)
            ):
                break
            if live_state.suites:
                set_render_hints(width=console.width, height=console.size[1])
                if not started:
                    live.start()
                    started = True
                live.update(render_dashboard(live_state), refresh=True)
            time.sleep(POLL_SECONDS)
    finally:
        if started:
            live.stop()

    # Reconcile the final summary from the complete journal, never from
    # whatever fragments arrived live.
    final_events = reader.read_all()
    incomplete = reader.parse_errors > 0
    for event in final_events:
        final_state.apply(event)
    incomplete |= any(e.get("type") == "event_dropped" for e in final_events)
    if final_state.producer_pids or final_state.suites or incomplete:
        incomplete |= not final_state.producers_all_exited()
        console.print()
        for part in render_run_summary(final_state, incomplete_stream=incomplete):
            console.print(part)
        for event in final_events:
            if event.get("type") == "producer_exit":
                for line in event.get("machine_lines", []):
                    print(line)
    if final_state.producer_pids - final_state.exited_pids:
        console.print(
            "[bold #FBBF24]▲[/] benchmark producer ended without a terminal "
            "event; this summary reflects the journal."
        )
    if args.cleanup:
        cleanup_journal(Journal(directory=journal_file.parent, path=journal_file))
    return 0


if __name__ == "__main__":
    sys.exit(run_renderer())
