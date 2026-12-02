"""Human-readable labels for engines and related sources."""

from __future__ import annotations

ENGINE_TITLE: dict[str, str] = {
    "docling": "Docling",
    "textlayer": "текстовый слой",
}


def engine_label(name: str) -> str:
    """Return display name for an engine id."""
    return ENGINE_TITLE.get(name, name)
