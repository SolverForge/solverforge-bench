#!/usr/bin/env python3.14
"""Launcher, transport-robustness and configuration-precedence tests.

These cover the defect classes the Opus review surfaced: zombie hangs in the
launcher wait loop, ``--display`` flag bleeding into the child command,
signal-death exit codes, journal liveness anchors, torn-line reads, and the
solver-output default reaching the configuration layer. All fixture-driven;
no solver runs.
"""

from __future__ import annotations

import pty
import tempfile
import os
import subprocess
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import run_benchmark_display as launcher  # noqa: E402

from solverforge_bench.config import finalize_benchmark_defaults  # noqa: E402
from solverforge_bench.presentation.state import RunState  # noqa: E402
from solverforge_bench.presentation.transport import (  # noqa: E402
    EventPublisher,
    JournalReader,
    create_journal,
    write_journal_header,
)


class PopDisplayTests(unittest.TestCase):
    def test_stops_at_double_dash(self) -> None:
        display, rest = launcher._pop_display(
            [
                "--display",
                "quiet",
                "--",
                "taskset",
                "-c",
                "0",
                "python",
                "run_benchmark.py",
                "cvrp",
                "--display",
                "verbose",
            ]
        )
        self.assertEqual(display, "quiet")
        self.assertEqual(
            rest,
            [
                "--",
                "taskset",
                "-c",
                "0",
                "python",
                "run_benchmark.py",
                "cvrp",
                "--display",
                "verbose",
            ],
        )

    def test_child_display_flag_passes_through(self) -> None:
        _, rest = launcher._pop_display(
            ["--", "run_benchmark.py", "--display", "verbose"]
        )
        self.assertEqual(rest, ["--", "run_benchmark.py", "--display", "verbose"])

    def test_env_default_when_no_flag(self) -> None:
        old = os.environ.get("BENCH_DISPLAY")
        os.environ["BENCH_DISPLAY"] = "plain"
        try:
            display, rest = launcher._pop_display(["--", "echo", "hi"])
            self.assertEqual(display, "plain")
            self.assertEqual(rest, ["--", "echo", "hi"])
        finally:
            if old is None:
                del os.environ["BENCH_DISPLAY"]
            else:
                os.environ["BENCH_DISPLAY"] = old


class ExitCodeTests(unittest.TestCase):
    def test_death_by_signal_maps_to_128_plus_signum(self) -> None:
        self.assertEqual(launcher._exit_code(-9), 137)
        self.assertEqual(launcher._exit_code(-15), 143)
        self.assertEqual(launcher._exit_code(1), 1)
        self.assertEqual(launcher._exit_code(0), 0)

    def test_child_signal_death_propagates_as_128_plus_signum(self) -> None:
        code = launcher.run_with_display(None, ["/bin/sh", "-c", "kill -9 $$"])
        self.assertEqual(code, 137)


class ChildWaitTests(unittest.TestCase):
    def test_run_child_waits_and_propagates_exit(self) -> None:
        self.assertEqual(launcher._run_child([sys.executable, "-c", "pass"]), 0)
        self.assertEqual(
            launcher._run_child([sys.executable, "-c", "raise SystemExit(3)"]), 3
        )


class ZombieWaitTests(unittest.TestCase):
    def test_popen_poll_detects_exit_immediately(self) -> None:
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        process.wait()  # exited but reaped via poll inside the helper
        self.assertTrue(launcher._wait_popen_exit(process, 2.0))

    def test_unreaped_child_is_detected_via_poll_not_kill(self) -> None:
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        deadline = time.monotonic() + 5.0
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        # The exited child is a zombie until reaped; poll() reaps it and must
        # return promptly — os.kill(pid, 0) on a zombie would still succeed.
        self.assertTrue(launcher._wait_popen_exit(process, 2.0))
        self.assertIsNotNone(process.poll())


class SessionTests(unittest.TestCase):
    def test_non_tty_does_not_create_session(self) -> None:
        with unittest.mock.patch.object(launcher, "create_journal") as create:
            with unittest.mock.patch.object(sys, "stderr", None):
                self.assertEqual(launcher.run_with_display("live", ["true"]), 0)
            create.assert_not_called()

    def test_two_waves_and_early_exit(self) -> None:
        producer = """
import os, sys
from solverforge_bench.presentation.console import journal_from_env
from solverforge_bench.presentation.transport import EventPublisher
p = EventPublisher(journal_from_env(), benchmark=sys.argv[1])
p.close(status=0, machine_lines=[sys.argv[1]])
"""
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_RUNTIME_DIR=tmp, TERM="xterm", PYTHONPATH="src")
            env.pop("NO_COLOR", None)
            env.pop("BENCH_DISPLAY_JOURNAL", None)
            master, slave = pty.openpty()
            try:
                for script in (
                    '"$1" -c "$2" first && sleep .65 && "$1" -c "$2" second; exit 7',
                    "exit 7",
                ):
                    result = subprocess.run(
                        [
                            sys.executable,
                            launcher.__file__,
                            "--display",
                            "live",
                            "--",
                            "/bin/sh",
                            "-c",
                            script,
                            "sh",
                            sys.executable,
                            producer,
                        ],
                        stdout=slave,
                        stderr=slave,
                        env=env,
                        timeout=5,
                    )
                    self.assertEqual(result.returncode, 7)
                    self.assertEqual(list(Path(tmp).iterdir()), [])
                import select

                self.assertTrue(select.select([master], [], [], 1)[0])
                self.assertIn(b"first\r\nsecond\r\n", os.read(master, 4096))
            finally:
                os.close(master)
                os.close(slave)


class JournalHeaderAnchorTests(unittest.TestCase):
    def test_anchor_header_does_not_block_producer_liveness(self) -> None:
        journal = create_journal()
        try:
            write_journal_header(journal, producer_pid=os.getpid())
            publisher = EventPublisher(journal, benchmark="cvrp")
            publisher.send({"type": "run_planned", "benchmark": "cvrp"})
            publisher.close(status=0, machine_lines=[])
            state = RunState()
            for event in JournalReader(journal.path).read_all():
                state.apply(event)
            # The anchor header records separately from real producers. Here
            # the test process is both anchor and publisher; production has
            # them in different processes.
            self.assertIn(os.getpid(), state.anchor_pids)
            self.assertTrue(state.producers_all_exited())
        finally:
            import shutil

            shutil.rmtree(journal.directory, ignore_errors=True)

    def test_anchor_death_is_visible_to_the_renderer(self) -> None:
        journal = create_journal()
        try:
            write_journal_header(journal, producer_pid=999999999)
            state = RunState()
            for event in JournalReader(journal.path).read_all():
                state.apply(event)
            self.assertIn(999999999, state.anchor_pids)
            try:
                os.kill(999999999, 0)
                alive = True
            except ProcessLookupError:
                alive = False
            self.assertFalse(alive)
        finally:
            import shutil

            shutil.rmtree(journal.directory, ignore_errors=True)


class TornLineTests(unittest.TestCase):
    def test_torn_final_line_is_not_consumed_until_complete(self) -> None:
        journal = create_journal()
        try:
            publisher = EventPublisher(journal, benchmark="cvrp")
            publisher.send({"type": "run_planned", "benchmark": "cvrp"})
            reader = JournalReader(journal.path)
            first = reader.poll()
            self.assertEqual(len(first), 2)  # header + run_planned
            # Simulate a producer dying mid-write.
            with journal.path.open("a", encoding="utf-8") as handle:
                handle.write('{"type":"attempt_star')
            self.assertEqual(reader.poll(), [])
            with journal.path.open("a", encoding="utf-8") as handle:
                handle.write('ted","instance":"a"}\n')
            second = reader.poll()
            self.assertEqual(len(second), 1)
            self.assertEqual(second[0]["type"], "attempt_started")
            publisher.close(status=0, machine_lines=[])
            events = reader.read_all()
            self.assertEqual(events[-1]["type"], "producer_exit")
            self.assertEqual(reader.parse_errors, 0)
        finally:
            import shutil

            shutil.rmtree(journal.directory, ignore_errors=True)

    def test_corrupt_complete_line_counts_as_loss(self) -> None:
        journal = create_journal()
        try:
            publisher = EventPublisher(journal, benchmark="cvrp")
            publisher.close(status=0, machine_lines=[])
            with journal.path.open("a", encoding="utf-8") as handle:
                handle.write("this is not json\n")
            reader = JournalReader(journal.path)
            reader.read_all()
            self.assertEqual(reader.parse_errors, 1)
        finally:
            import shutil

            shutil.rmtree(journal.directory, ignore_errors=True)

    def test_multibyte_tear_does_not_crash(self) -> None:
        journal = create_journal()
        try:
            publisher = EventPublisher(journal, benchmark="cvrp")
            publisher.send({"type": "run_planned", "benchmark": "cvrp"})
            reader = JournalReader(journal.path)
            reader.poll()
            with journal.path.open("ab") as handle:
                handle.write('{"type":"x","text":"меди'.encode("utf-8"))
            self.assertEqual(reader.poll(), [])  # torn, not consumed, no crash
            with journal.path.open("ab") as handle:
                handle.write(' dne"}\n'.encode("utf-8"))
            events = reader.poll()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["text"], "меди dne")
            publisher.close(status=0, machine_lines=[])
        finally:
            import shutil

            shutil.rmtree(journal.directory, ignore_errors=True)


class MultiProducerRoutingTests(unittest.TestCase):
    def test_events_route_by_benchmark_tag(self) -> None:
        journal = create_journal()
        try:
            first = EventPublisher(journal, benchmark="hospital-scale")
            first.send(
                {
                    "type": "run_planned",
                    "benchmark": "hospital-scale",
                    "title": "Hospital Scale",
                    "category": "huge_scale",
                    "expected_count": 4,
                }
            )
            first.send(
                {
                    "type": "attempt_started",
                    "benchmark": "hospital-scale",
                    "instance": "hs-1",
                    "solver": "solverforge",
                    "time_limit_seconds": 300,
                    "watchdog_seconds": 375.0,
                    "start_monotonic": time.monotonic(),
                }
            )
            second = EventPublisher(journal, benchmark="delivery-scale")
            second.send(
                {
                    "type": "run_planned",
                    "benchmark": "delivery-scale",
                    "title": "Delivery Scale",
                    "category": "huge_scale",
                    "expected_count": 4,
                }
            )
            second.send(
                {
                    "type": "case_started",
                    "benchmark": "delivery-scale",
                    "index": 0,
                    "total": 1,
                    "dataset": "ds",
                    "dataset_set": "c",
                    "instance": "ds-1",
                    "instance_size": None,
                }
            )
            state = RunState()
            for event in JournalReader(journal.path).read_all():
                state.apply(event)
            hospital = state.suite("hospital-scale")
            delivery = state.suite("delivery-scale")
            self.assertIsNotNone(hospital)
            self.assertIsNotNone(delivery)
            self.assertEqual(hospital.active_attempt.instance, "hs-1")
            self.assertEqual(delivery.current_case.instance, "ds-1")
            first.close(status=0, machine_lines=[])
            self.assertFalse(state.producers_all_exited())
            second.close(status=0, machine_lines=[])
            state2 = RunState()
            for event in JournalReader(journal.path).read_all():
                state2.apply(event)
            self.assertTrue(state2.producers_all_exited())
        finally:
            import shutil

            shutil.rmtree(journal.directory, ignore_errors=True)


class SolverOutputDefaultTests(unittest.TestCase):
    def test_finalize_uses_display_default(self) -> None:
        args = type(
            "A",
            (),
            {
                "show_solver_output": None,
                "wall_time_tolerance": None,
                "watchdog_multiplier": None,
                "watchdog_grace_seconds": None,
                "run_kind": None,
                "nightly": None,
                "save_postgres": None,
                "log_level": None,
                "capture_solver_output": None,
                "postgres_url": None,
            },
        )()
        finalize_benchmark_defaults(args, show_solver_output_default=False)
        self.assertFalse(args.show_solver_output)

    def test_explicit_value_beats_display_default(self) -> None:
        args = type(
            "A",
            (),
            {
                "show_solver_output": True,
                "wall_time_tolerance": None,
                "watchdog_multiplier": None,
                "watchdog_grace_seconds": None,
                "run_kind": None,
                "nightly": None,
                "save_postgres": None,
                "log_level": None,
                "capture_solver_output": None,
                "postgres_url": None,
            },
        )()
        finalize_benchmark_defaults(args, show_solver_output_default=False)
        self.assertTrue(args.show_solver_output)

    def test_legacy_call_still_defaults_to_true(self) -> None:
        args = type(
            "A",
            (),
            {
                "show_solver_output": None,
                "wall_time_tolerance": None,
                "watchdog_multiplier": None,
                "watchdog_grace_seconds": None,
                "run_kind": None,
                "nightly": None,
                "save_postgres": None,
                "log_level": None,
                "capture_solver_output": None,
                "postgres_url": None,
            },
        )()
        finalize_benchmark_defaults(args)
        self.assertTrue(args.show_solver_output)


if __name__ == "__main__":
    unittest.main()
