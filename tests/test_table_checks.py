"""P13: проверки таблиц — числа, десятичные разделители, единицы, сетка."""

from __future__ import annotations

from pathlib import Path

from docling_core.types.doc import (
    BoundingBox,
    CoordOrigin,
    DoclingDocument,
    ProvenanceItem,
    TableCell,
    TableData,
)

from pdfbench.audit import ChangeLog
from pdfbench.processing import tables as tbl


def _cell(text: str, r: int, c: int) -> TableCell:
    return TableCell(
        text=text,
        start_row_offset_idx=r,
        start_col_offset_idx=c,
        end_row_offset_idx=r + 1,
        end_col_offset_idx=c + 1,
    )


def _doc_with_table(cells: list[list[str]], page_no: int | None = 1) -> DoclingDocument:
    rows = len(cells)
    cols = len(cells[0]) if rows else 0
    data = TableData(num_rows=rows, num_cols=cols, table_cells=[])
    data.table_cells = [
        _cell(text, r, c)
        for r, row in enumerate(cells)
        for c, text in enumerate(row)
    ]
    doc = DoclingDocument(name="p13")
    if page_no is not None:
        prov = ProvenanceItem(
            page_no=page_no,
            bbox=BoundingBox(
                l=10, t=700, r=300, b=200, coord_origin=CoordOrigin.BOTTOMLEFT
            ),
            charspan=(0, 10),
        )
        doc.add_table(data=data, prov=prov)
    else:
        doc.add_table(data=data)
    return doc


def _run(doc, page_text: str, tmp_path: Path, monkeypatch) -> tuple[dict, list[dict]]:
    monkeypatch.setattr(tbl, "_load_page_texts", lambda path: {1: page_text})
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p13")
    summary = tbl.check_tables(doc, tmp_path / "x.pdf", changes=log)
    return summary, log.read()


def test_clean_table_no_defects(tmp_path: Path, monkeypatch) -> None:
    doc = _doc_with_table([["Масса", "12.5 кг"], ["Длина", "7"]])
    summary, rows = _run(doc, "Масса 12.5 кг Длина 7", tmp_path, monkeypatch)
    assert summary["checked_cells"] == 4
    assert summary["numbers_checked"] == 2
    assert summary["defects"] == 0
    assert rows == []


def test_number_mismatch_detected(tmp_path: Path, monkeypatch) -> None:
    doc = _doc_with_table([["Масса", "12.6 кг"]])
    summary, rows = _run(doc, "Масса 12.5 кг", tmp_path, monkeypatch)
    assert summary["defects"] == 1
    assert rows[0]["decision"] == "defect"
    assert rows[0]["reason"] == "numeric_mismatch"
    assert rows[0]["rule_id"] == "table_check"
    assert "12.6" in rows[0]["evidence"]
    assert rows[0]["page_no"] == 1


def test_decimal_separator_change_detected(tmp_path: Path, monkeypatch) -> None:
    doc = _doc_with_table([["Масса", "12,5 кг"]])
    summary, rows = _run(doc, "Масса 12.5 кг", tmp_path, monkeypatch)
    assert summary["defects"] == 1
    assert rows[0]["reason"] == "decimal_separator"


def test_unit_change_detected(tmp_path: Path, monkeypatch) -> None:
    doc = _doc_with_table([["Масса", "12.5 г"]])
    summary, rows = _run(doc, "Масса 12.5 кг", tmp_path, monkeypatch)
    reasons = [r["reason"] for r in rows]
    assert "unit_mismatch" in reasons
    assert summary["defects"] == len(rows)


def test_thousands_grouping_change_detected(tmp_path: Path, monkeypatch) -> None:
    doc = _doc_with_table([["Объём", "1 000 мл"]])
    _summary, rows = _run(doc, "Объём 1000 мл", tmp_path, monkeypatch)
    reasons = [r["reason"] for r in rows]
    assert "decimal_separator" in reasons


def test_grid_shape_defect(tmp_path: Path, monkeypatch) -> None:
    # Заявлено num_cols=2, но ячейки занимают 3 колонки → ширина сетки ≠ num_cols.
    data = TableData(num_rows=1, num_cols=2, table_cells=[])
    data.table_cells = [
        _cell("A", 0, 0),
        _cell("B", 0, 1),
        _cell("C", 0, 2),
    ]
    doc = DoclingDocument(name="p13-grid")
    doc.add_table(data=data)
    monkeypatch.setattr(tbl, "_load_page_texts", lambda path: {1: "A B C"})
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p13")
    tbl.check_tables(doc, tmp_path / "x.pdf", changes=log)
    rows = log.read()
    assert any(r["reason"] == "grid_shape" for r in rows)


def test_missing_page_text_is_skipped(tmp_path: Path, monkeypatch) -> None:
    doc = _doc_with_table([["Масса", "12.5 кг"]], page_no=1)
    monkeypatch.setattr(tbl, "_load_page_texts", lambda path: {})
    summary = tbl.check_tables(doc, tmp_path / "x.pdf")
    assert summary["defects"] == 0
    assert summary["checked_cells"] == 0


def test_table_without_prov_uses_full_text(tmp_path: Path, monkeypatch) -> None:
    doc = _doc_with_table([["Масса", "12.5 кг"]], page_no=None)
    summary, rows = _run(doc, "Прочий текст. Масса 12.5 кг", tmp_path, monkeypatch)
    assert summary["defects"] == 0
    assert rows == []


def test_facade_and_engine_imports() -> None:
    from pdfbench.engines.docling_engine import check_tables as via_engine
    from pdfbench.engines.docling_postprocess import check_tables as via_facade

    assert via_engine is tbl.check_tables
    assert via_facade is tbl.check_tables
