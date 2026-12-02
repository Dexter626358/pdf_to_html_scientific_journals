from __future__ import annotations

from typing import Any

from pdfbench.normalizers.base import Normalizer
from pdfbench.schema import Document

SUPPORTED_NORMALIZERS = ("docling",)


def get_normalizer(name: str, config: dict[str, Any]) -> Normalizer:
    key = name.strip().lower().replace("-", "_")
    if key == "docling":
        from pdfbench.normalizers.docling_norm import DoclingNormalizer

        return DoclingNormalizer(config)
    raise KeyError(
        f"Unknown normalizer: {name!r}. Supported: {', '.join(SUPPORTED_NORMALIZERS)}"
    )


def normalize_engine_output(
    engine: str, out_dir: Any, config: dict[str, Any], source_pdf: str
) -> Document:
    norm = get_normalizer(engine, config)
    doc = norm.normalize(out_dir, source_pdf=source_pdf)
    from pathlib import Path

    path = Path(out_dir) / "blocks.json"
    doc.model_dump_json_file(path)
    return doc


__all__ = [
    "SUPPORTED_NORMALIZERS",
    "Normalizer",
    "get_normalizer",
    "normalize_engine_output",
]
