"""Static text encoding guard.

An em dash, arrow or ellipsis that was decoded as Windows-1252 and saved again
becomes ``â€”`` / ``â†’`` / ``â€¦``. It is valid UTF-8, so nothing complains --
but the dashboard shows the garbage. This test keeps that from coming back.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"

#: Sequences produced when UTF-8 bytes are read as Windows-1252.
_MOJIBAKE = ("\u00e2\u20ac", "\u00e2\u2020", "\u00c3\u00a2", "\u00c3\u00a9")


def mojibake_lines(text: str) -> list[int]:
    """Return 1-based line numbers that contain Windows-1252 mojibake."""
    return [
        lineno
        for lineno, line in enumerate(text.splitlines(), start=1)
        if any(marker in line for marker in _MOJIBAKE)
    ]


class TestMojibakeGuard:
    def test_detects_windows_1252_mojibake(self) -> None:
        sample = 'a\nx = "\u00e2\u20ac\u201d";\ny = "\u00e2\u2020\u2019";\n'
        assert mojibake_lines(sample) == [2, 3]

    def test_allows_proper_unicode_punctuation(self) -> None:
        sample = 'a\nx = "\u2014";\ny = "\u2192";\nz = "\u2026";\n'
        assert mojibake_lines(sample) == []

    def test_static_assets_have_no_mojibake(self) -> None:
        offenders: list[str] = []
        for pattern in ("*.js", "*.html", "*.css"):
            for asset in sorted(STATIC.glob(pattern)):
                text = asset.read_text(encoding="utf-8")
                for lineno in mojibake_lines(text):
                    offenders.append(f"{asset.name}:{lineno}")
        message = f"mojibake (Windows-1252 double-encoding) in static assets: {offenders}"
        assert not offenders, message
