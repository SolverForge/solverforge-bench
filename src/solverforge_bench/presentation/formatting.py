"""Pure formatting helpers for the presentation layer.

Rounding happens only here, at render time. All comparisons and aggregations
use the stored numeric values at full precision elsewhere.
"""

from __future__ import annotations

from rich.markup import escape

MISSING = "—"


def safe_text(value: object) -> str:
    """Escape arbitrary text so it can never be read as Rich markup."""

    return escape(str(value))


def format_cost(value: float | int | None) -> str:
    """Render an objective cost with thousands separators."""

    if value is None:
        return MISSING
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,.2f}"
    return f"{int(value):,}"


def format_gap(quality_ratio: float | None) -> str:
    """Render a gap from a quality ratio: ``(ratio - 1) * 100`` percent.

    The sign is preserved; a negative gap means the result beat the reference.
    """

    if quality_ratio is None:
        return MISSING
    percent = (quality_ratio - 1) * 100
    return f"{percent:+.2f}%"


def format_percent(fraction: float | None) -> str:
    if fraction is None:
        return MISSING
    return f"{fraction * 100:.1f}%"


def format_duration(seconds: float | None) -> str:
    """Render a measured duration: ``42ms``, ``983ms``, ``1.03s``, ``300.12s``."""

    if seconds is None:
        return MISSING
    if seconds < 1:
        return f"{seconds * 1000:.0f}ms"
    if seconds < 10:
        return f"{seconds:.2f}s"
    return f"{seconds:.2f}s"


def format_clock(seconds: float | None) -> str:
    """Render a whole-run duration as ``HH:MM:SS``."""

    if seconds is None:
        return MISSING
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def truncate_middle(text: str, width: int) -> str:
    """Cell-width aware middle truncation for long paths and names."""

    from rich.cells import cell_len

    if width <= 0 or cell_len(text) <= width:
        return text
    if width <= 1:
        return "…"
    keep = width - 1
    left = keep // 2
    right = keep - left
    return f"{text[:left]}…{text[cell_len(text) - right :]}"


def short_path(path: str | None, width: int = 48) -> str:
    """Shorten a path for live views; full paths stay in the final report."""

    if path is None:
        return MISSING
    return truncate_middle(str(path), width)


def renderable_width_lines(text: str, width: int) -> list[str]:
    """Return the rendered lines of ``text`` exceeding ``width`` (check tool)."""

    from rich.cells import cell_len

    return [line for line in text.splitlines() if cell_len(line) > width]
