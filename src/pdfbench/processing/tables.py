"""Table-cell text cleanup (P09) and table integrity checks (P13)."""

from __future__ import annotations

import re
from typing import Any

from pdfbench.processing._common import _item_page_no
from pdfbench.processing.text_rules import clean_prose_text


def cleanup_table_cells(doc: Any, *, changes: Any | None = None) -> int:
    """Apply prose cleanup to table cells (no formula-artifact heals)."""
    changed = 0
    for table in getattr(doc, "tables", []) or []:
        data = getattr(table, "data", None)
        grid = getattr(data, "grid", None) if data is not None else None
        if not grid:
            continue
        for row in grid:
            for cell in row:
                raw = getattr(cell, "text", None) or ""
                if not raw:
                    continue
                cleaned = clean_prose_text(raw)
                if cleaned != raw:
                    cell.text = cleaned
                    changed += 1
                    if changes is not None:
                        changes.record(
                            stage="postprocess",
                            rule_id="cleanup_table_cell",
                            decision="applied",
                            old=raw,
                            new=cleaned,
                            block_id=str(getattr(table, "self_ref", "") or ""),
                            page_no=_item_page_no(table),
                        )
    return changed


# ---------------------------------------------------------------------------
# P13: проверки таблиц — сверка чисел, разделителей и единиц с текстовым
# слоем PDF. Дефекты только фиксируются в журнале, текст не изменяется.
# ---------------------------------------------------------------------------

_WS_RE = re.compile(r"\s+")
# Число: целое, с десятичным разделителем, либо группами тысяч через пробел.
_NUMBER_RE = re.compile(
    r"(?<![\w.,])\d{1,3}(?:[\u00A0\u202F ]\d{3})+(?:[.,]\d+)?(?![\w.,])"
    r"|(?<![\w.,])\d+(?:[.,]\d+)?(?![\w.,])"
)
# Единица после числа: буквы/греческие/символы % и степенные метки, до 12 символов.
_UNIT_RE = re.compile(
    r"(?P<num>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>[A-Za-zА-Яа-яΩωµμ°%⁻⁰¹²³⁴⁵⁶⁷⁸⁹·×/]+(?:\s?[·/]\s?[A-Za-zА-Яа-я]+)?)"
)


def _norm_check_text(text: str) -> str:
    """Нормализовать текст для сверки: пробелы, минус и точки-группировки."""
    t = (text or "").replace("\u00A0", " ").replace("\u202F", " ")
    t = t.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    return _WS_RE.sub(" ", t).strip()


def _load_page_texts(pdf_path: Any) -> dict[int, str]:
    """Текстовый слой PDF постранично (PyMuPDF), нормализованный."""
    import pymupdf

    texts: dict[int, str] = {}
    doc = pymupdf.open(str(pdf_path))
    try:
        for idx, page in enumerate(doc, start=1):
            texts[idx] = _norm_check_text(page.get_text())
    finally:
        doc.close()
    return texts


def _canon_digits(token: str) -> str:
    """Число без групповых пробелов и разделителей — для сравнения цифр."""
    return re.sub(r"[\s.,\u00A0\u202F]", "", token)


def _page_number_tokens(page_text: str) -> list[str]:
    return [m.group(0) for m in _NUMBER_RE.finditer(page_text)]


def _table_grid_shape_defects(table: Any) -> list[str]:
    """Базовый контроль сетки: равная длина строк и соответствие num_cols."""
    defects: list[str] = []
    data = getattr(table, "data", None)
    grid = getattr(data, "grid", None) if data is not None else None
    if data is None:
        return defects
    cells = getattr(data, "table_cells", None) or []
    num_cols = getattr(data, "num_cols", None)
    num_rows = getattr(data, "num_rows", None)
    if cells:
        max_col = max(
            int(getattr(c, "end_col_offset_idx", 0) or 0) for c in cells
        )
        max_row = max(
            int(getattr(c, "end_row_offset_idx", 0) or 0) for c in cells
        )
        # Ячейка за пределами заявленной сетки — молчаливая потеря данных:
        # grid обрезается до num_cols/num_rows, текст ячейки не попадает в вывод.
        if num_cols and max_col > int(num_cols):
            defects.append(
                f"cell extends to col {max_col} beyond num_cols={num_cols}"
            )
        if num_rows and max_row > int(num_rows):
            defects.append(
                f"cell extends to row {max_row} beyond num_rows={num_rows}"
            )
    if not grid:
        return defects
    widths = {len(row) for row in grid}
    if len(widths) > 1:
        defects.append(f"rows have different lengths {sorted(widths)}")
    if num_cols and widths and max(widths) != int(num_cols):
        defects.append(f"num_cols={num_cols} but grid width={max(widths)}")
    if num_rows and len(grid) != int(num_rows):
        defects.append(f"num_rows={num_rows} but grid rows={len(grid)}")
    return defects


def check_tables(
    doc: Any,
    pdf_path: Any,
    *,
    changes: Any | None = None,
) -> dict[str, Any]:
    """P13: сверить числа, разделители и единицы ячеек с текстовым слоем PDF.

    Не изменяет документ. Каждая находка пишется в журнал как
    ``decision="defect"`` с ``reason`` = numeric_mismatch |
    decimal_separator | unit_mismatch | grid_shape.
    Возвращает сводку: checked_cells, numbers_checked, defects.
    """
    tables = getattr(doc, "tables", []) or []
    summary: dict[str, Any] = {"checked_cells": 0, "numbers_checked": 0, "defects": 0}
    if not tables:
        return summary

    page_texts = _load_page_texts(pdf_path)
    all_text = " ".join(page_texts.values())

    def record(table: Any, cell_text: str, reason: str, evidence: str) -> None:
        summary["defects"] += 1
        if changes is not None:
            changes.record(
                stage="postprocess",
                rule_id="table_check",
                decision="defect",
                old=cell_text,
                new="",
                block_id=str(getattr(table, "self_ref", "") or ""),
                page_no=_item_page_no(table),
                evidence=evidence,
                reason=reason,
            )

    for table in tables:
        for defect in _table_grid_shape_defects(table):
            record(table, "", "grid_shape", defect)
        data = getattr(table, "data", None)
        grid = getattr(data, "grid", None) if data is not None else None
        if not grid:
            continue
        page_no = _item_page_no(table)
        page_text = page_texts.get(page_no, "") if page_no else all_text
        if not page_text:
            continue
        page_numbers = _page_number_tokens(page_text)
        page_digits = {_canon_digits(tok) for tok in page_numbers}

        for row in grid:
            for cell in row:
                raw = getattr(cell, "text", None) or ""
                if not raw:
                    continue
                summary["checked_cells"] += 1
                cell_text = _norm_check_text(raw)
                for m in _NUMBER_RE.finditer(cell_text):
                    token = m.group(0)
                    summary["numbers_checked"] += 1
                    if token in page_numbers:
                        continue
                    canon = _canon_digits(token)
                    if canon in page_digits:
                        record(
                            table,
                            raw,
                            "decimal_separator",
                            f"number '{token}' appears on page {page_no} "
                            "with a different decimal/group separator",
                        )
                    else:
                        record(
                            table,
                            raw,
                            "numeric_mismatch",
                            f"number '{token}' not found on page {page_no}",
                        )
                for m in _UNIT_RE.finditer(cell_text):
                    num, unit = m.group("num"), m.group("unit")
                    canon = _canon_digits(num)
                    unit_ok = any(
                        _canon_digits(tok) == canon
                        and re.search(
                            re.escape(tok) + r"\s*" + re.escape(unit),
                            page_text,
                            flags=re.IGNORECASE,
                        )
                        for tok in page_numbers
                    )
                    if unit_ok:
                        continue
                    if canon in page_digits:
                        record(
                            table,
                            raw,
                            "unit_mismatch",
                            f"unit '{unit}' after number '{num}' not found "
                            f"on page {page_no}",
                        )
    return summary


__all__ = ["check_tables", "cleanup_table_cells"]
