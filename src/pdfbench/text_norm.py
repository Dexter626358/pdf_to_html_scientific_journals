"""Text normalization for comparison (NFC, hyphenation, whitespace, quotes)."""

from __future__ import annotations

import re
import unicodedata

_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)", re.UNICODE)
_WS = re.compile(r"\s+", re.UNICODE)

_QUOTE_MAP = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u2032": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2033": '"',
        "\u00ab": '"',
        "\u00bb": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00ad": "",
    }
)


def normalize_text(text: str, *, lowercase: bool = True) -> str:
    """Normalize text without changing meaning or spelling."""
    if not text:
        return ""
    out = unicodedata.normalize("NFC", text)
    out = out.translate(_QUOTE_MAP)
    out = _HYPHEN_BREAK.sub(r"\1\2", out)
    out = out.replace("\r\n", "\n").replace("\r", "\n")
    out = _WS.sub(" ", out).strip()
    if lowercase:
        out = out.casefold()
    return out


def tokenize(text: str) -> list[str]:
    norm = normalize_text(text)
    return [t for t in re.findall(r"[\w\-]+", norm, flags=re.UNICODE) if t]
