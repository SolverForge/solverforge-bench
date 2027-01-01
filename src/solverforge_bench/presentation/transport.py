"""Run-scoped journal transport between benchmark producers and the renderer.

The journal is a private, line-delimited JSON file under a 0700 directory. It is
the only transport: producers append and never block, the renderer polls and
reconciles the final summary from the complete journal. There is no network
socket, no daemon, and no permanent state; the directory is removed when the
renderer exits cleanly.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

MAX_LINE_BYTES = 256 * 1024


@dataclass(frozen=True)
class Journal:
    directory: Path
    path: Path


def create_journal() -> Journal:
    """Create a private run-scoped journal directory."""

    base = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir())
    directory = base / f"solverforge-bench-display-{os.getpid()}-{os.urandom(3).hex()}"
    directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    os.chmod(directory, 0o700)
    return Journal(directory=directory, path=directory / "events.jsonl")


class EventPublisher:
    """Producer side: append events to the journal without ever blocking.

    Every write is a single small append-and-flush on an O_APPEND file, so
    multiple suite producers can share one journal safely.
    """

    def __init__(self, journal: Journal, *, benchmark: str) -> None:
        self._journal = journal
        self._seq = 0
        self._handle = journal.path.open("a", encoding="utf-8")
        self._write(
            {
                "type": "journal_header",
                "producer_pid": os.getpid(),
                "producer_ppid": os.getppid(),
                "benchmark": benchmark,
            }
        )

    @property
    def path(self) -> Path:
        return self._journal.path

    @property
    def directory(self) -> Path:
        return self._journal.directory

    def send(self, event: Mapping[str, Any]) -> None:
        self._seq += 1
        payload = {"producer_pid": os.getpid(), "seq": self._seq, **event}
        self._write(payload)

    def close(self, *, status: int, machine_lines: list[str]) -> None:
        self._write(
            {
                "type": "producer_exit",
                "producer_pid": os.getpid(),
                "seq": self._seq + 1,
                "status": status,
                "machine_lines": machine_lines,
            }
        )
        self._handle.close()

    def _write(self, payload: Mapping[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False, default=str)
        if len(line.encode()) > MAX_LINE_BYTES:
            line = json.dumps(
                {
                    "type": "event_dropped",
                    "reason": "oversized",
                    "event_type": payload.get("type"),
                }
            )
        self._handle.write(line + "\n")
        self._handle.flush()


class JournalReader:
    """Renderer side: incremental tail reads of the journal."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._offset = 0
        self.parse_errors = 0

    def poll(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        try:
            with self.path.open("rb") as handle:
                handle.seek(self._offset)
                data = handle.read()
        except FileNotFoundError:
            return []
        # Only complete newline-terminated lines are consumed. A torn final
        # line from a live producer stays unconsumed so the next poll re-reads
        # it whole; a newline-terminated corrupt line counts as display loss.
        end = data.rfind(b"\n")
        if end == -1:
            return []
        complete, self._offset = data[: end + 1], self._offset + end + 1
        for raw in complete.split(b"\n"):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                event = json.loads(stripped)
                if isinstance(event, dict):
                    events.append(event)
                else:
                    self.parse_errors += 1
            except (UnicodeDecodeError, json.JSONDecodeError):
                self.parse_errors += 1
        return events

    def read_all(self) -> list[dict[str, Any]]:
        self._offset = 0
        self.parse_errors = 0
        events = self.poll()
        if self.path.exists() and self.path.stat().st_size != self._offset:
            self.parse_errors += 1
        return events


def cleanup_journal(journal: "Journal") -> None:
    """Remove the private journal directory (renderer-side, clean exit only)."""

    if (
        journal.path != journal.directory / "events.jsonl"
        or not re.fullmatch(
            r"solverforge-bench-display-[0-9]+-[0-9a-f]{6}", journal.directory.name
        )
        or journal.directory.is_symlink()
    ):
        return
    try:
        journal.path.unlink(missing_ok=True)
        journal.directory.rmdir()
    except OSError:
        pass


def write_journal_header(journal: "Journal", *, producer_pid: int) -> None:
    """Write a launcher-owned liveness anchor into a fresh journal.

    Anchor pids are not real producers: the renderer only requires them to
    stay alive, and finalizes when they die without a sentinel (crash,
    SIGKILL). Real producer liveness comes from each producer's own
    ``journal_header``/``producer_exit`` pair written by ``EventPublisher``.
    """

    journal.path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "type": "journal_header",
        "producer_pid": producer_pid,
        "anchor": True,
        "benchmark": "launcher",
    }
    with journal.path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        handle.flush()
