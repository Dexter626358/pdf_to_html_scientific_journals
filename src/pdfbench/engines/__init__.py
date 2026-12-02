"""PDF conversion engines (Docling only)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pdfbench.engines.base import Engine, Result

if TYPE_CHECKING:
    from collections.abc import Callable

SUPPORTED_ENGINES = ("docling",)


def get_engine_factory(name: str) -> Callable[[dict], Engine]:
    key = name.strip().lower().replace("-", "_")
    if key == "docling":
        from pdfbench.engines.docling_engine import DoclingEngine

        return DoclingEngine
    raise KeyError(
        f"Unknown engine: {name!r}. Supported: {', '.join(SUPPORTED_ENGINES)}"
    )


__all__ = [
    "SUPPORTED_ENGINES",
    "Engine",
    "Result",
    "get_engine_factory",
]
