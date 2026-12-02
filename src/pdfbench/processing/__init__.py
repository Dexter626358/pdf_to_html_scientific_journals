"""Thematic Docling postprocess modules (P09)."""

from __future__ import annotations

from pdfbench.processing import figures, formulas, metadata, paragraphs, tables, whitespace
from pdfbench.processing.pipeline import clean_text_content, cleanup_document_texts

__all__ = [
    "clean_text_content",
    "cleanup_document_texts",
    "figures",
    "formulas",
    "metadata",
    "paragraphs",
    "tables",
    "whitespace",
]
