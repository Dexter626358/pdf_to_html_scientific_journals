"""Orchestrator: apply thematic cleanup by block type (P09)."""

from __future__ import annotations

import logging
from typing import Any

from pdfbench.processing._common import _item_page_no
from pdfbench.processing.formulas import (
    FORMULA_STATUS_SUSPICIOUS,
    classify_formula_text,
    set_formula_status,
)
from pdfbench.processing.tables import cleanup_table_cells
from pdfbench.processing.text_rules import (
    clean_formula_text,
    clean_prose_text,
    clean_text_content,
)

logger = logging.getLogger(__name__)


def _is_formula_item(item: Any) -> bool:
    from docling_core.types.doc import FormulaItem

    if isinstance(item, FormulaItem):
        return True
    label = getattr(item, "label", None)
    return label is not None and "formula" in str(label).lower()


def cleanup_document_texts(doc: Any, *, changes: Any | None = None) -> int:
    """Apply type-aware cleanup to texts and table cells; write changes.jsonl."""
    from docling_core.types.doc import TextItem

    changed = 0
    for item in getattr(doc, "texts", []) or []:
        if not isinstance(item, TextItem) and not hasattr(item, "text"):
            continue
        raw = getattr(item, "text", None) or ""
        is_formula = _is_formula_item(item)
        cleaned = clean_formula_text(raw) if is_formula else clean_prose_text(raw)
        if cleaned != raw:
            item.text = cleaned
            changed += 1
            if changes is not None:
                changes.record(
                    stage="postprocess",
                    rule_id="cleanup_text",
                    decision="applied",
                    old=raw,
                    new=cleaned,
                    block_id=str(getattr(item, "self_ref", "") or ""),
                    page_no=_item_page_no(item),
                )
        if is_formula:
            status = classify_formula_text(cleaned or raw)
            set_formula_status(item, status)
            if status == FORMULA_STATUS_SUSPICIOUS:
                if not getattr(item, "orig", None):
                    item.orig = raw
                orig = None
            else:
                orig = getattr(item, "orig", None)
        else:
            orig = getattr(item, "orig", None)
        if orig:
            orig_cleaned = (
                clean_formula_text(orig) if is_formula else clean_prose_text(orig)
            )
            if orig_cleaned != orig:
                item.orig = orig_cleaned

    changed += cleanup_table_cells(doc, changes=changes)

    if changed:
        logger.info("Почистил текст: %d фрагментов", changed)
    return changed


__all__ = [
    "clean_text_content",
    "cleanup_document_texts",
    "clean_prose_text",
    "clean_formula_text",
]
