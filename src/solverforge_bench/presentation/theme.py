"""Shared terminal theme: palette, glyph vocabulary and style tokens."""

from __future__ import annotations

from rich.theme import Theme

# Semantic palette. The brand emerald marks SolverForge identity only; the best
# competitive result is always gold regardless of which solver produced it.
PALETTE: dict[str, str] = {
    "brand": "#10B981",
    "brand.bright": "#34D399",
    "heading": "#67E8F9",
    "active": "#60A5FA",
    "accent": "#C4B5FD",
    "best": "#FFC24B",
    "success": "#4ADE80",
    "warning": "#FBBF24",
    "failure": "#FB7185",
    "muted": "#94A3B8",
    "border": "#475569",
}

# Glyph vocabulary. Every glyph has an ASCII fallback used for narrow or
# low-capability rendering.
GLYPHS = {
    "check": "✓",
    "cross": "✗",
    "active": "●",
    "pending": "○",
    "best": "◆",
    "attention": "▲",
    "detail": "↳",
    "arrow": "→",
    "missing": "—",
}

GLYPHS_ASCII = {
    "check": "ok",
    "cross": "X",
    "active": ">",
    "pending": ".",
    "best": "*",
    "attention": "!",
    "detail": "  ",
    "arrow": "->",
    "missing": "-",
}


def glyphs(ascii_fallback: bool = False) -> dict[str, str]:
    """Return the glyph vocabulary, ASCII when the terminal cannot do Unicode."""

    return dict(GLYPHS_ASCII if ascii_fallback else GLYPHS)


def build_theme() -> Theme:
    """Build the Rich theme used by every renderer surface."""

    styles = {
        "brand": f"bold {PALETTE['brand']}",
        "brand.bright": f"bold {PALETTE['brand.bright']}",
        "heading": f"bold {PALETTE['heading']}",
        "active": f"bold {PALETTE['active']}",
        "accent": PALETTE["accent"],
        "best": f"bold {PALETTE['best']}",
        "success": f"bold {PALETTE['success']}",
        "warning": f"bold {PALETTE['warning']}",
        "failure": f"bold {PALETTE['failure']}",
        "muted": PALETTE["muted"],
        "border": PALETTE["border"],
        "rule": PALETTE["border"],
        "table.header": f"bold {PALETTE['heading']}",
        "solverforge": f"bold {PALETTE['brand']}",
        "number": "bold",
        "muted.number": PALETTE["muted"],
        "label": "dim",
    }
    return Theme(styles)
