"""Text helpers shared by the CLI, the dashboard and the prompt hook."""

from __future__ import annotations

import unicodedata


def clean(text: object) -> str:
    """Make untrusted text safe for a terminal (no escape sequences or control characters)."""
    return "".join(c if c.isprintable() else "?" for c in str(text))


def fold(text: str) -> str:
    """Lowercase and strip accents for matching."""
    if text.isascii():  # most text, and several times faster: this runs on every prompt
        return text.lower()
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
