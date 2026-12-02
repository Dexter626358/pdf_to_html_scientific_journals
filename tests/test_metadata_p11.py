"""P11: метаданные статьи (УДК/ГРНТИ/DOI/EDN/даты)."""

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

from pdfbench.processing.metadata import (
    promote_meta_identifiers,
    split_meta_identifier_lines,
)

FONT = Path(r"C:\Windows\Fonts\arial.ttf")


def _make_pdf(path: Path, text: str) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page(width=420, height=300)
    page.insert_text(
        (40, 100),
        text,
        fontsize=9,
        fontname="arial",
        fontfile=str(FONT),
    )
    pdf.save(path)
    pdf.close()


def _doc_with_prov(text: str) -> DoclingDocument:
    doc = DoclingDocument(name="p11")
    doc.add_text(
        label=DocItemLabel.TEXT,
        text=text,
        prov=ProvenanceItem(
            page_no=1,
            bbox=BoundingBox(
                l=35, t=212, r=400, b=195, coord_origin=CoordOrigin.BOTTOMLEFT
            ),
            charspan=(0, len(text)),
        ),
    )
    return doc


def test_p11_edn_and_dates_split_into_lines() -> None:
    raw = (
        "Индекс УДК 537.622 Код ГРНТИ 29.19 "
        "DOI: 10.31857/S0015323024010042 EDN: ZRSZGV "
        "Поступила в редакцию 04.10.2023 г."
    )
    lines = split_meta_identifier_lines(raw)
    assert "Индекс УДК 537.622" in lines
    assert "Код ГРНТИ 29.19" in lines
    assert "DOI: 10.31857/S0015323024010042" in lines
    assert "EDN: ZRSZGV" in lines
    assert any(line.startswith("Поступила в редакцию") for line in lines)


def test_p11_glued_meta_without_coordinates_preserved() -> None:
    text = (
        "состоИндекс УДК 537.622 Код ГРНТИ 29.19 "
        "DOI: 10.31857/S0015323024010042 янию"
    )
    doc = _doc_with_prov(text)

    # Без PDF координатного подтверждения нет — текст не меняем.
    assert promote_meta_identifiers(doc) == 0
    assert doc.texts[0].text == text
    assert len(doc.texts) == 1


def test_p11_glued_meta_confirmed_by_pdf_is_extracted(tmp_path: Path) -> None:
    text = (
        "состоИндекс УДК 537.622 Код ГРНТИ 29.19 "
        "DOI: 10.31857/S0015323024010042 янию"
    )
    pdf_path = tmp_path / "meta.pdf"
    _make_pdf(
        pdf_path,
        "Индекс УДК 537.622 Код ГРНТИ 29.19 DOI: 10.31857/S0015323024010042",
    )
    doc = _doc_with_prov(text)

    assert promote_meta_identifiers(doc, pdf_path=pdf_path) == 3
    assert doc.texts[0].text == "состоянию"
    texts = [item.text for item in doc.texts]
    assert "Индекс УДК 537.622" in texts
    assert "Код ГРНТИ 29.19" in texts
    assert "DOI: 10.31857/S0015323024010042" in texts


def test_p11_pdf_without_markers_does_not_change_text(tmp_path: Path) -> None:
    text = (
        "состоИндекс УДК 537.622 Код ГРНТИ 29.19 "
        "DOI: 10.31857/S0015323024010042 янию"
    )
    pdf_path = tmp_path / "other.pdf"
    _make_pdf(pdf_path, "совершенно другой текст без реквизитов")
    doc = _doc_with_prov(text)

    assert promote_meta_identifiers(doc, pdf_path=pdf_path) == 0
    assert doc.texts[0].text == text
