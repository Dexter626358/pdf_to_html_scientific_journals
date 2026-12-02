"""P10: геометрически безопасная склейка абзацев."""

from __future__ import annotations

from docling_core.types.doc import (
    BoundingBox,
    CoordOrigin,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
)

from pdfbench.engines.docling_postprocess import merge_broken_paragraphs


def _prov(page: int, left: float, top: float, right: float, bottom: float) -> ProvenanceItem:
    return ProvenanceItem(
        page_no=page,
        bbox=BoundingBox(
            l=left,
            t=top,
            r=right,
            b=bottom,
            coord_origin=CoordOrigin.BOTTOMLEFT,
        ),
        charspan=(0, 1),
    )


def _para(doc: DoclingDocument, text: str, prov: ProvenanceItem) -> object:
    return doc.add_text(label=DocItemLabel.TEXT, text=text, prov=prov)


def _pair_texts() -> tuple[str, str]:
    return (
        "кристаллическая структура может быть описана",
        "пространственной группой P6₃22.",
    )


def test_p10_merges_confirmed_continuation_and_keeps_provenance() -> None:
    doc = DoclingDocument(name="p10-a")
    left_text, right_text = _pair_texts()
    _para(doc, left_text, _prov(1, 60, 300, 300, 318))
    _para(doc, right_text, _prov(1, 60, 296, 300, 278))

    assert merge_broken_paragraphs(doc) == 1
    merged = doc.texts[0]
    assert left_text in merged.text and right_text in merged.text
    # provenance обеих частей сохранён
    assert len(merged.prov) == 2
    assert {int(p.page_no) for p in merged.prov} == {1}


def test_p10_does_not_merge_through_heading() -> None:
    doc = DoclingDocument(name="p10-b")
    left_text, right_text = _pair_texts()
    _para(doc, left_text, _prov(1, 60, 420, 300, 402))
    doc.add_text(
        label=DocItemLabel.SECTION_HEADER,
        text="ВВЕДЕНИЕ",
        prov=_prov(1, 60, 392, 300, 378),
    )
    _para(doc, right_text, _prov(1, 60, 360, 300, 342))

    assert merge_broken_paragraphs(doc) == 0
    assert len(doc.texts) == 3


def test_p10_does_not_merge_through_formula() -> None:
    doc = DoclingDocument(name="p10-c")
    left_text, right_text = _pair_texts()
    _para(doc, left_text, _prov(1, 60, 560, 300, 542))
    doc.add_formula(text="E = mc^2", prov=_prov(1, 60, 536, 300, 510))
    _para(doc, right_text, _prov(1, 60, 500, 300, 482))

    assert merge_broken_paragraphs(doc) == 0
    assert len(doc.texts) == 3


def test_p10_does_not_merge_across_columns() -> None:
    doc = DoclingDocument(name="p10-d")
    left_text, right_text = _pair_texts()
    _para(doc, left_text, _prov(1, 60, 120, 300, 102))
    _para(doc, right_text, _prov(1, 320, 700, 560, 682))

    assert merge_broken_paragraphs(doc) == 0


def test_p10_does_not_merge_across_large_gap() -> None:
    doc = DoclingDocument(name="p10-e")
    left_text, right_text = _pair_texts()
    _para(doc, left_text, _prov(1, 60, 420, 300, 402))
    _para(doc, right_text, _prov(1, 60, 340, 300, 322))

    assert merge_broken_paragraphs(doc) == 0


def test_p10_falls_back_to_text_when_no_provenance() -> None:
    doc = DoclingDocument(name="p10-f")
    left_text, right_text = _pair_texts()
    doc.add_text(label=DocItemLabel.TEXT, text=left_text)
    doc.add_text(label=DocItemLabel.TEXT, text=right_text)

    assert merge_broken_paragraphs(doc) == 1


def test_p10_structural_blocker_without_coordinates() -> None:
    """P10: заголовок между абзацами блокирует склейку даже без координат."""
    doc = DoclingDocument(name="p10-g")
    left_text, right_text = _pair_texts()
    doc.add_text(label=DocItemLabel.TEXT, text=left_text)
    doc.add_text(label=DocItemLabel.SECTION_HEADER, text="ВВЕДЕНИЕ")
    doc.add_text(label=DocItemLabel.TEXT, text=right_text)

    assert merge_broken_paragraphs(doc) == 0
    assert len(doc.texts) == 3


def test_p10_hyphen_merge_provenance_points_to_fragments() -> None:
    """P10: при удалении дефиса переноса обе prov указывают на свои фрагменты."""
    doc = DoclingDocument(name="p10-h")
    doc.add_text(label=DocItemLabel.TEXT, text="об-", prov=_prov(1, 60, 300, 300, 282))
    doc.add_text(
        label=DocItemLabel.TEXT, text="разцов", prov=_prov(1, 60, 278, 300, 260)
    )

    assert merge_broken_paragraphs(doc) == 1
    merged = doc.texts[0]
    assert merged.text == "образцов"
    spans = [tuple(prov.charspan) for prov in merged.prov]
    assert spans == [(0, 2), (2, 8)]


def test_p10_chain_keeps_each_fragment_span() -> None:
    """P10: при цепочке из трёх фрагментов границы каждого prov сохраняются."""
    doc = DoclingDocument(name="p10-i")
    doc.add_text(label=DocItemLabel.TEXT, text="об-", prov=_prov(1, 60, 300, 300, 282))
    doc.add_text(
        label=DocItemLabel.TEXT, text="разцов", prov=_prov(1, 60, 278, 300, 260)
    )
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="материала.",
        prov=_prov(1, 60, 256, 300, 238),
    )

    assert merge_broken_paragraphs(doc) == 2
    merged = doc.texts[0]
    assert merged.text == "образцов материала."
    spans = [tuple(prov.charspan) for prov in merged.prov]
    assert spans == [(0, 2), (2, 8), (9, 19)]


def test_p10_topleft_large_gap_blocks_merge() -> None:
    """P10: TOPLEFT-координаты нормализуются — зазор 340 pt блокирует склейку."""
    doc = DoclingDocument(name="p10-j")
    left_text, right_text = _pair_texts()
    doc.add_text(
        label=DocItemLabel.TEXT,
        text=left_text,
        prov=ProvenanceItem(
            page_no=1,
            bbox=BoundingBox(l=60, t=20, r=300, b=40, coord_origin=CoordOrigin.TOPLEFT),
            charspan=(0, 1),
        ),
    )
    doc.add_text(
        label=DocItemLabel.TEXT,
        text=right_text,
        prov=ProvenanceItem(
            page_no=1,
            bbox=BoundingBox(
                l=60, t=380, r=300, b=400, coord_origin=CoordOrigin.TOPLEFT
            ),
            charspan=(0, 1),
        ),
    )

    assert merge_broken_paragraphs(doc) == 0
    assert len(doc.texts) == 2
