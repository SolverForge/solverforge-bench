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
    render_machine_tail,
    render_run_summary,
)
from solverforge_bench.presentation.theme import build_theme
from solverforge_bench.presentation.transport import (
    Journal,
    JournalReader,
    cleanup_journal,
)

POLL_SECONDS = 0.25
STALL_SECONDS = 5.0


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
    producer_pid: int | None = args.producer_pid
    anchor_pid: int | None = None
    exit_events: list[dict] = []
    last_event_monotonic = time.monotonic()

    console = Console(highlight=False, emoji=False, theme=build_theme())

    def anchor_dead_quiet() -> bool:
        if anchor_pid is None:
            return False
        if _pid_alive(anchor_pid):
            return False
        return (time.monotonic() - last_event_monotonic) > STALL_SECONDS

    with Live(
        _waiting_frame(),
        console=console,
        refresh_per_second=4,
        transient=True,
        screen=False,
    ) as live:
        while not (live_state.producers_all_exited() or anchor_dead_quiet()):
            events = reader.poll()
            if events:
                last_event_monotonic = time.monotonic()
            for event in events:
                kind = event.get("type")
                if kind == "journal_header":
                    header_pid = event.get("producer_pid")
                    if producer_pid is None and isinstance(header_pid, int):
                        producer_pid = header_pid
                    if event.get("anchor") and isinstance(header_pid, int):
                        anchor_pid = header_pid
                if kind == "producer_exit":
                    exit_events.append(dict(event))
                live_state.apply(event)
            set_render_hints(width=console.width, height=console.size[1])
            live.update(render_dashboard(live_state))
            time.sleep(POLL_SECONDS)

    # Reconcile the final summary from the complete journal, never from
    # whatever fragments arrived live.
    final_events = reader.read_all()
    incomplete = reader.parse_errors > 0
    for event in final_events:
        final_state.apply(event)
    console.print()
    for part in render_run_summary(final_state, incomplete_stream=incomplete):
        console.print(part)
    printed_tail = False
    for exit_event in exit_events or [
        event for event in final_events if event.get("type") == "producer_exit"
    ]:
        machine_lines = exit_event.get("machine_lines") or []
        if machine_lines:
            console.print(render_machine_tail([str(line) for line in machine_lines]))
            printed_tail = True
    if not exit_events and not printed_tail:
        console.print(
            "[bold #FBBF24]▲[/] benchmark producer ended without a terminal "
            "event; this summary reflects the journal."
        )
    if args.cleanup:
        cleanup_journal(Journal(directory=journal_file.parent, path=journal_file))
    return 0


if __name__ == "__main__":
    sys.exit(run_renderer())
