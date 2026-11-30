"""Curated, user-editable keywords preloaded into a fresh news store.

A brand-new dashboard has no keyword rules, and the worker refuses to store
unmatched headlines, so the news feed stayed empty until someone visited
Settings. These defaults make the first run useful without hiding the fact
that they are ordinary editable rules: users can change or delete each one on
the Settings -> Market News keywords panel. Set
``KITE_ALERTS_NEWS_DEFAULT_KEYWORDS=0`` to start with an empty rule list.
"""

from __future__ import annotations

#: (keyword, optional ticker). Broad market terms chosen to match ordinary
#: Indian and global financial headlines without flooding the feed.
DEFAULT_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("Nifty", ""),
    ("Sensex", ""),
    ("RBI", ""),
    ("IPO", ""),
    ("earnings", ""),
    ("inflation", ""),
    ("budget", ""),
    ("rally", ""),
)
