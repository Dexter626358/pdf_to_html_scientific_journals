"""P12: безопасный конвейер формул — синтаксис, сверка с PDF, fallback."""

from __future__ import annotations

from pathlib import Path

import pymupdf
from docling_core.types.doc import (
    BoundingBox,
    CoordOrigin,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
)

from pdfbench.audit import ChangeLog
from pdfbench.processing import formulas as f
from pdfbench.processing.figures import export_formula_image


def _pdf_with_text(tmp_path: Path, text: str = "E = 1.23") -> Path:
    path = tmp_path / "formula.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    # Вставка в известный прямоугольник (top-left PDF coords).
    page.insert_text((40, 80), text, fontsize=14)
    doc.save(path)
    doc.close()
    return path


def _formula_doc(text: str, *, page_no: int = 1) -> DoclingDocument:
    doc = DoclingDocument(name="p12")
    # BOTTOMLEFT: t=верх, b=низ. Страница 400 pt → область около y=80 top ≈ b=320,t=340?
    # insert_text baseline ~80 from top → top-left y≈65..90.
    # page_height=400 → bottomleft t = 400-65=335, b=400-95=305.
    prov = ProvenanceItem(
        page_no=page_no,
        bbox=BoundingBox(
            l=35, t=340, r=160, b=300, coord_origin=CoordOrigin.BOTTOMLEFT
        ),
        charspan=(0, len(text)),
    )
    doc.add_text(label=DocItemLabel.FORMULA, text=text, prov=prov)
    return doc


def test_latex_syntax_detects_replacement_and_braces() -> None:
    assert "replacement_char" in f.latex_syntax_issues("a = 1\ufffd")
    assert "unbalanced_braces" in f.latex_syntax_issues(r"\frac{1{2}")
    assert "unbalanced_env_array" in f.latex_syntax_issues(
        r"\begin{array}{l} x \end{array} \begin{array}{l}"
    )
    assert f.latex_syntax_issues(r"E = mc^{2}") == []
    assert f.classify_formula_text("a = 1\ufffd") == f.FORMULA_STATUS_SUSPICIOUS


def test_verify_digits_against_pdf_words() -> None:
    words = [(0, 0, 1, 1, "E"), (2, 0, 3, 1, "="), (4, 0, 5, 1, "1.23")]
    ok, reason = f.verify_formula_against_pdf_words(r"E = 1.23", words)
    assert ok
    assert "matched" in reason

    bad, reason2 = f.verify_formula_against_pdf_words(r"E = 9.99", words)
    assert not bad
    assert "digit_mismatch" in reason2


def test_verified_formula_stays_valid(tmp_path: Path) -> None:
    pdf = _pdf_with_text(tmp_path, "E = 1.23")
    doc = _formula_doc(r"E = 1.23")
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p12")
    summary = f.verify_formulas(doc, pdf, out_dir=tmp_path, changes=log)
    assert summary["valid"] == 1
    assert summary["fallback"] == 0
    item = doc.texts[0]
    assert item.text == r"E = 1.23"
    assert f.get_formula_status(item) == f.FORMULA_STATUS_VALID
    assert log.read() == []


def test_untrusted_formula_falls_back_to_image(tmp_path: Path) -> None:
    # В области нет уравнения — re-OCR не восстановит LaTeX.
    pdf = _pdf_with_text(tmp_path, "noise zz")
    # Битый LaTeX + цифры, которых нет в PDF.
    doc = _formula_doc(r"Hom pach = 9.99 \begin{array}{")
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p12")
    summary = f.verify_formulas(doc, pdf, out_dir=tmp_path, changes=log)
    assert summary["fallback"] == 1
    item = doc.texts[0]
    assert item.text == f.FORMULA_NOT_DECODED
    assert f.get_formula_status(item) == f.FORMULA_STATUS_FALLBACK_IMAGE
    assert item.orig and "Hom pach" in item.orig
    rows = log.read()
    assert len(rows) == 1
    assert rows[0]["decision"] == "defect"
    assert rows[0]["rule_id"] == "verify_formulas"
    assert "fallback_image" in rows[0]["reason"]
    images = list((tmp_path / "images" / "formulas").glob("*.png"))
    assert images


def test_mismatch_rerecognized_from_pdf_region(tmp_path: Path) -> None:
    """Битый LaTeX, но PDF-область даёт простое уравнение → recovery."""
    pdf = _pdf_with_text(tmp_path, "g = 2.05")
    doc = _formula_doc(r"<!-- formula-not-decoded -->")
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p12")
    summary = f.verify_formulas(doc, pdf, out_dir=tmp_path, changes=log)
    assert summary["recovered"] == 1
    item = doc.texts[0]
    assert item.text == r"g = 2.05"
    assert f.get_formula_status(item) == f.FORMULA_STATUS_VALID
    rows = log.read()
    assert rows[0]["reason"] == "rerecognized"


def test_rerecognize_simple_equation() -> None:
    words = [
        (0, 0, 10, 10, "g"),
        (12, 0, 20, 10, "="),
        (22, 0, 40, 10, "2.05"),
    ]
    latex = f.rerecognize_formula_region(words)
    assert latex == r"g = 2.05"


def test_export_formula_image_writes_png(tmp_path: Path) -> None:
    pdf = _pdf_with_text(tmp_path, "A = 1")
    dest = tmp_path / "crop.png"
    assert export_formula_image(
        pdf, page_no=1, bbox_xyxy=(30, 60, 120, 100), dest=dest
    )
    assert dest.is_file()
    assert dest.stat().st_size > 0


def test_facade_exports_verify_formulas() -> None:
    from pdfbench.engines import docling_postprocess as dp

    assert callable(dp.verify_formulas)
    assert callable(dp.export_formula_image)
    assert callable(dp.latex_syntax_issues)
    assert dp.FORMULA_NOT_DECODED == f.FORMULA_NOT_DECODED
