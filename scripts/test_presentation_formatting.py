#!/usr/bin/env python3.14
"""Formatting and display-mode resolution tests for the presentation layer."""

from __future__ import annotations

import os
import unittest

from solverforge_bench.presentation.display import (
    DISPLAY_MODES,
    console_stream_logging,
    default_show_solver_output,
    resolve_display_mode,
)
from solverforge_bench.presentation.formatting import (
    format_clock,
    format_cost,
    format_duration,
    format_gap,
    safe_text,
    truncate_middle,
)


class FormatCostTests(unittest.TestCase):
    def test_integer_cost_gets_thousands_separators(self) -> None:
        self.assertEqual(format_cost(27591), "27,591")
        self.assertEqual(format_cost(100000), "100,000")

    def test_zero_is_zero_not_missing(self) -> None:
        self.assertEqual(format_cost(0), "0")

    def test_missing_is_em_dash(self) -> None:
        self.assertEqual(format_cost(None), "—")

    def test_fractional_cost_keeps_two_decimals(self) -> None:
        self.assertEqual(format_cost(1.5), "1.50")


class FormatGapTests(unittest.TestCase):
    def test_exact_reference_is_zero_percent(self) -> None:
        self.assertEqual(format_gap(1.0), "+0.00%")

    def test_worse_than_reference_is_positive(self) -> None:
        self.assertEqual(format_gap(1.0125), "+1.25%")

    def test_better_than_reference_keeps_negative_sign(self) -> None:
        self.assertEqual(format_gap(0.9975), "-0.25%")

    def test_missing_is_em_dash(self) -> None:
        self.assertEqual(format_gap(None), "—")


class FormatDurationTests(unittest.TestCase):
    def test_millisecond_range(self) -> None:
        self.assertEqual(format_duration(0.042), "42ms")
        self.assertEqual(format_duration(0.983), "983ms")

    def test_second_range(self) -> None:
        self.assertEqual(format_duration(1.034), "1.03s")
        self.assertEqual(format_duration(300.115), "300.12s")

    def test_missing_is_em_dash(self) -> None:
        self.assertEqual(format_duration(None), "—")

    def test_clock_format(self) -> None:
        self.assertEqual(format_clock(34), "00:00:34")
        self.assertEqual(format_clock(892), "00:14:52")
        self.assertEqual(format_clock(9798), "02:43:18")


class TruncateTests(unittest.TestCase):
    def test_short_text_passes_through(self) -> None:
        self.assertEqual(truncate_middle("short", 10), "short")

    def test_long_text_is_cut_to_width(self) -> None:
        text = "logs/cvrp_20270101/solvers/x-n101-k25__solverforge__10s.stdout.log"
        self.assertLessEqual(len(truncate_middle(text, 30)), 30)


class SafeTextTests(unittest.TestCase):
    def test_markup_is_escaped(self) -> None:
        escaped = safe_text("[red]bold[/red]")
        self.assertNotIn("\x1b[", escaped)
        self.assertTrue(escaped.startswith("\\["))


class ResolveDisplayModeTests(unittest.TestCase):
    def test_auto_on_tty_is_live(self) -> None:
        self.assertEqual(
            resolve_display_mode(
                "auto", stdout_tty=True, stderr_tty=True, term="xterm-256color"
            ),
            "live",
        )

    def test_auto_redirected_is_verbose_machine_behavior(self) -> None:
        self.assertEqual(
            resolve_display_mode("auto", stdout_tty=False, stderr_tty=True),
            "verbose",
        )
        self.assertEqual(
            resolve_display_mode(None, stdout_tty=True, stderr_tty=False),
            "verbose",
        )

    def test_auto_no_color_downgrades_to_plain(self) -> None:
        self.assertEqual(
            resolve_display_mode(
                "auto",
                stdout_tty=True,
                stderr_tty=True,
                term="xterm-256color",
                no_color=True,
            ),
            "plain",
        )

    def test_auto_dumb_term_downgrades_to_plain(self) -> None:
        self.assertEqual(
            resolve_display_mode("auto", stdout_tty=True, stderr_tty=True, term="dumb"),
            "plain",
        )

    def test_explicit_live_redirected_downgrades_to_verbose(self) -> None:
        self.assertEqual(
            resolve_display_mode("live", stdout_tty=False, stderr_tty=False),
            "verbose",
        )

    def test_explicit_modes_pass_through(self) -> None:
        for mode in ("plain", "verbose", "quiet"):
            self.assertEqual(
                resolve_display_mode(mode, stdout_tty=False, stderr_tty=False),
                mode,
            )

    def test_unknown_mode_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            resolve_display_mode("fancy", stdout_tty=True, stderr_tty=True)

    def test_mode_vocabulary(self) -> None:
        self.assertEqual(DISPLAY_MODES, ("auto", "live", "plain", "verbose", "quiet"))

    def test_console_logging_only_in_machine_modes(self) -> None:
        self.assertTrue(console_stream_logging("verbose"))
        self.assertFalse(console_stream_logging("live"))
        self.assertFalse(console_stream_logging("plain"))
        self.assertFalse(console_stream_logging("quiet"))

    def test_solver_output_default_follows_mode(self) -> None:
        self.assertTrue(default_show_solver_output("verbose"))
        self.assertFalse(default_show_solver_output("live"))
        self.assertFalse(default_show_solver_output("plain"))
        self.assertFalse(default_show_solver_output("quiet"))


class NoColorEnvironmentTests(unittest.TestCase):
    def test_no_color_environment_is_detected_by_caller_not_resolver(self) -> None:
        # The resolver takes no_color as an argument; the CLI reads NO_COLOR.
        os.environ["NO_COLOR"] = "1"
        try:
            no_color = "NO_COLOR" in os.environ
            self.assertEqual(
                resolve_display_mode(
                    "auto",
                    stdout_tty=True,
                    stderr_tty=True,
                    term="xterm-256color",
                    no_color=no_color,
                ),
                "plain",
            )
        finally:
            del os.environ["NO_COLOR"]


if __name__ == "__main__":
    unittest.main()
