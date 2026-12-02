"""Blocks from PDF text layer (PyMuPDF) as alignment reference."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from pdfbench.schema import Block, BlockType, Document
from pdfbench.text_norm import normalize_text


def extract_textlayer_document(pdf_path: Path | str, engine_name: str = "textlayer") -> Document:
    path = Path(pdf_path)
    doc = pymupdf.open(path)
    blocks: list[Block] = []
    order = 0
    for page_idx, page in enumerate(doc, start=1):
        raw = page.get_text("dict")
        b_i = 0
        for block in raw.get("blocks", []):
            if block.get("type") != 0:
                continue
            lines = []
            for line in block.get("lines", []):
                spans = [s.get("text", "") for s in line.get("spans", [])]
                lines.append("".join(spans))
            text = normalize_text("\n".join(lines), lowercase=False)
            if not text:
                continue
            order += 1
            b_i += 1
            bbox = block.get("bbox")
            blocks.append(
                Block(
                    id=f"p{page_idx}_b{b_i}",
                    page=page_idx,
                    type=BlockType.other,
                    text=text,
                    bbox=[float(x) for x in bbox] if bbox else None,
                    reading_order=order,
                    engine_raw_type="pymupdf:text",
                    confidence=None,
                )
            )
    page_count = len(doc)
    doc.close()
    return Document(
        source_pdf=str(path),
        engine=engine_name,
        engine_version=(
            pymupdf.version[0] if isinstance(pymupdf.version, tuple) else str(pymupdf.version)
        ),
        page_count=page_count,
        blocks=blocks,
    )


def extract_raw_text(pdf_path: Path | str) -> str:
    path = Path(pdf_path)
    doc = pymupdf.open(path)
    parts = [page.get_text() for page in doc]
    doc.close()
    return "\n".join(parts)
