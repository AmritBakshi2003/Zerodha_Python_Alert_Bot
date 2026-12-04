"""Static CSS integrity guard.

A lone backslash line is a CSS syntax error. It silently invalidated the whole
``.bot-alerts-tile`` rule once, so a later ``max-height`` fix appeared to do
nothing. This test keeps that class of bug from coming back.
"""

from __future__ import annotations

import re
from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"

_LONE_BACKSLASH = re.compile(r"^\s*\\\s*$")


def _lone_backslash_lines(text: str) -> list[int]:
    """Return 1-based line numbers that consist only of a backslash."""
    return [
        lineno
        for lineno, line in enumerate(text.splitlines(), start=1)
        if _LONE_BACKSLASH.match(line)
    ]


class TestLoneBackslashGuard:
    def test_detects_a_lone_backslash(self) -> None:
        sample = ".a { color: red; }\n\\\n.b { color: blue; }\n"
        assert _lone_backslash_lines(sample) == [2]

    def test_allows_escapes_inside_values(self) -> None:
        sample = '.a::after { content: "\\\\"; }\n.b { color: blue; }\n'
        assert _lone_backslash_lines(sample) == []

    def test_static_stylesheets_have_no_lone_backslash(self) -> None:
        offenders: list[str] = []
        for css in sorted(STATIC.glob("*.css")):
            for lineno in _lone_backslash_lines(css.read_text(encoding="utf-8")):
                offenders.append(f"{css.name}:{lineno}")
        message = f"lone backslash line(s) break CSS parsing near the next rule: {offenders}"
        assert not offenders, message
