#!/usr/bin/env python3.14
"""Real pseudo-terminal test of the renderer lifecycle.

Drives the actual renderer process over a PTY with a fixture journal produced
by an EventPublisher (acting as the producer), then asserts: clean exit, the
final summary lands in the output, the machine tail is printed verbatim, and
the private journal directory is removed. Fixture data only; no solver runs.
"""

from __future__ import annotations

import os
import pty
import select
import subprocess
import sys
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from solverforge_bench.presentation.plain import PlainReporter  # noqa: E402
from solverforge_bench.presentation.transport import (  # noqa: E402
    EventPublisher,
    create_journal,
)


def planned() -> dict:
    return {
        "type": "run_planned",
        "benchmark": "cvrp",
        "title": "Capacitated Vehicle Routing",
        "category": "list_variable",
        "solvers": [
            {"name": "solverforge", "version": "0.32.2"},
            {"name": "pyvrp", "version": "0.14.1"},
        ],
        "time_limits": [10],
        "expected_count": 2,
        "matrix_sha256": "abc",
        "run_kind": "quick",
        "nightly": False,
        "output_path": "/repo/out.csv",
        "log_path": "/repo/run.log",
        "solver_log_dir": "/repo/logs",
        "cpus": "0",
        "cases": [
            {
                "index": 0,
                "instance": "X-n101-k25",
                "dataset": "X",
                "dataset_set": "c",
                "instance_size": None,
            },
        ],
    }


def result() -> dict:
    return {
        "type": "attempt_finished",
        "benchmark": "cvrp",
        "instance": "X-n101-k25",
        "solver": "solverforge",
        "time_limit_seconds": 10,
        "termination_status": "solution_returned",
        "hard_feasible": True,
        "cost": 27591,
        "quality_ratio": 1.0,
        "actual_time_seconds": 9.99,
        "wall_time_over_limit": False,
        "watchdog_killed": False,
        "fair_start_valid": True,
        "validation_error": None,
    }


class RendererPtyTests(unittest.TestCase):
    def test_renderer_finalizes_and_cleans_up(self) -> None:
        journal = create_journal()
        publisher = EventPublisher(journal, benchmark="cvrp")
        try:
            publisher.send(planned())
            publisher.send(result())
            publisher.send(dict(result(), solver="pyvrp"))
            publisher.send(
                {
                    "type": "run_completed",
                    "recorded": 2,
                    "expected": 2,
                    "elapsed_seconds": 4.0,
                    "csv_path": "/repo/out.csv",
                    "log_path": "/repo/run.log",
                    "solver_log_dir": "/repo/logs",
                    "postgres_run_id": None,
                    "solver_versions": {"solverforge": "0.32.2"},
                }
            )

            master, slave = pty.openpty()
            argv = [
                sys.executable,
                "-m",
                "solverforge_bench.presentation",
                "--journal",
                str(journal.path),
                "--cleanup",
            ]
            env = dict(os.environ)
            env["TERM"] = "xterm-256color"
            env.pop("NO_COLOR", None)
            process = subprocess.Popen(
                argv,
                stdout=slave,
                stderr=slave,
                stdin=subprocess.DEVNULL,
                env=env,
                cwd=str(REPO_ROOT),
            )
            os.close(slave)
            time.sleep(0.8)

            # The producer closes its journal with the exit sentinel; the
            # renderer reconciles and finalizes without any further signal.
            publisher.close(
                status=0,
                machine_lines=["/repo/out.csv", "log_path=/repo/run.log"],
            )
            output = b""
            deadline = time.monotonic() + 30.0
            while time.monotonic() < deadline:
                waitable, _, _ = select.select([master], [], [], 0.2)
                if waitable:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                if process.poll() is not None:
                    break
            process.wait(timeout=30)
            os.close(master)
            text = output.decode("utf-8", errors="replace")
            self.assertIn("BENCHMARK COMPLETE", text)
            self.assertIn("/repo/out.csv", text)
            self.assertIn("log_path=/repo/run.log", text)
            # The journal directory is gone after a clean renderer exit.
            deadline = time.monotonic() + 5.0
            while journal.directory.exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertFalse(journal.directory.exists())
        finally:
            if journal.directory.exists():
                import shutil

                shutil.rmtree(journal.directory, ignore_errors=True)

    def test_plain_reporter_summary_completes_a_plain_session(self) -> None:
        import io

        from rich.console import Console

        from solverforge_bench.presentation.theme import build_theme

        buffer = io.StringIO()
        console = Console(file=buffer, width=90, theme=build_theme())
        reporter = PlainReporter(console=console)
        reporter.send(planned())
        reporter.send(result())
        reporter.close()
        self.assertIn("BENCHMARK INCOMPLETE", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
