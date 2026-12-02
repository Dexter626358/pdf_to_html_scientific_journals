"""P14: привязка подписей к рисункам и сохранение текста графиков."""

from __future__ import annotations

from pathlib import Path

from docling_core.types.doc import (
    BoundingBox,
    CoordOrigin,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
)

from pdfbench.audit import ChangeLog
from pdfbench.processing import figures as fig


def _prov(page: int, l: float, t: float, r: float, b: float) -> ProvenanceItem:
    return ProvenanceItem(
        page_no=page,
        bbox=BoundingBox(l=l, t=t, r=r, b=b, coord_origin=CoordOrigin.BOTTOMLEFT),
        charspan=(0, 10),
    )


def test_attach_chart_texts_preserved_on_picture(tmp_path: Path) -> None:
    doc = DoclingDocument(name="p14-attach")
    pic = doc.add_picture(prov=_prov(1, 60, 600, 300, 400))
    doc.add_text(
        label=DocItemLabel.TEXT, text="100", prov=_prov(1, 70, 590, 90, 580), parent=pic
    )
    doc.add_text(
        label=DocItemLabel.TEXT, text="1 К-ВЭС", prov=_prov(1, 100, 500, 160, 490), parent=pic
    )

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p14")
    assert fig.attach_chart_texts_to_pictures(doc, changes=log) == 1
    assert fig.get_chart_text(pic) == ["100", "1 К-ВЭС"]
    row = log.read()[0]
    assert row["rule_id"] == "attach_chart_texts"
    assert row["decision"] == "applied"
    assert row["block_id"] == "#/pictures/0"

    # После prune тексты вырезаны из потока, но остались свойством рисунка.
    removed = fig.prune_chart_overlay_texts(doc, changes=log)
    assert removed == 2
    remaining = [
        t.text for t, _lvl in doc.iterate_items() if hasattr(t, "text")
    ]
    assert "100" not in remaining and "1 К-ВЭС" not in remaining
    assert fig.get_chart_text(pic) == ["100", "1 К-ВЭС"]


def test_link_caption_below_picture(tmp_path: Path) -> None:
    doc = DoclingDocument(name="p14-link")
    pic = doc.add_picture(prov=_prov(1, 60, 600, 300, 400))
    cap = doc.add_text(
        label=DocItemLabel.CAPTION,
        text="Ил. 1. Спектр.",
        prov=_prov(1, 60, 380, 300, 370),
    )
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p14")
    assert fig.link_figure_captions(doc, changes=log) == 1
    assert fig._get_meta(pic, fig.CAPTION_REF_META_KEY) == "#/texts/0"
    assert fig._get_meta(cap, fig.FIGURE_REF_META_KEY) == "#/pictures/0"
    row = log.read()[0]
    assert row["decision"] == "linked"
    assert row["reason"] == "figure_caption_link"
    assert row["new"] == "#/pictures/0"


def test_link_caption_above_picture(tmp_path: Path) -> None:
    doc = DoclingDocument(name="p14-above")
    doc.add_picture(prov=_prov(1, 60, 600, 300, 400))
    cap = doc.add_text(
        label=DocItemLabel.CAPTION,
        text="Ил. 2. Схема.",
        prov=_prov(1, 60, 650, 300, 640),
    )
    assert fig.link_figure_captions(doc) == 1
    assert fig._get_meta(cap, fig.FIGURE_REF_META_KEY) == "#/pictures/0"


def test_no_link_across_pages_or_large_gap(tmp_path: Path) -> None:
    doc = DoclingDocument(name="p14-nolink")
    doc.add_picture(prov=_prov(1, 60, 600, 300, 400))
    # Подпись на другой странице.
    doc.add_text(
        label=DocItemLabel.CAPTION,
        text="Ил. 3. График.",
        prov=_prov(2, 60, 380, 300, 370),
    )
    # Подпись на той же странице, но далеко (зазор 340 pt > max_gap).
    doc.add_text(
        label=DocItemLabel.CAPTION,
        text="Ил. 4. Далёкий график.",
        prov=_prov(1, 60, 40, 300, 30),
    )
    assert fig.link_figure_captions(doc) == 0


def test_nearest_caption_wins(tmp_path: Path) -> None:
    doc = DoclingDocument(name="p14-nearest")
    doc.add_picture(prov=_prov(1, 60, 600, 300, 400))
    near = doc.add_text(
        label=DocItemLabel.CAPTION,
        text="Ил. 5. Близко.",
        prov=_prov(1, 60, 380, 300, 370),
    )
    far = doc.add_text(
        label=DocItemLabel.CAPTION,
        text="Ил. 6. Дальше.",
        prov=_prov(1, 60, 300, 300, 290),
    )
    assert fig.link_figure_captions(doc) == 1
    assert fig._get_meta(near, fig.FIGURE_REF_META_KEY) == "#/pictures/0"
    assert fig._get_meta(far, fig.FIGURE_REF_META_KEY) is None


def test_caption_survives_prune(tmp_path: Path) -> None:
    """P14 acceptance: подпись не теряется при вырезании текста графика."""
    doc = DoclingDocument(name="p14-keep-cap")
    pic = doc.add_picture(prov=_prov(1, 60, 600, 300, 400))
    doc.add_text(
        label=DocItemLabel.TEXT, text="100", prov=_prov(1, 70, 590, 90, 580), parent=pic
    )
    cap = doc.add_text(
        label=DocItemLabel.CAPTION,
        text="Ил. 7. Спектр.",
        prov=_prov(1, 60, 380, 300, 370),
    )
    assert fig.attach_chart_texts_to_pictures(doc) == 1
    assert fig.prune_chart_overlay_texts(doc) == 1
    assert fig.link_figure_captions(doc) == 1
    texts = [t.text for t, _lvl in doc.iterate_items() if hasattr(t, "text")]
    assert "Ил. 7. Спектр." in texts
    assert fig._get_meta(cap, fig.FIGURE_REF_META_KEY) == "#/pictures/0"


def test_facade_exports() -> None:
    from pdfbench.engines.docling_postprocess import (
        attach_chart_texts_to_pictures,
        get_chart_text,
        link_figure_captions,
    )

    assert attach_chart_texts_to_pictures is fig.attach_chart_texts_to_pictures
    assert link_figure_captions is fig.link_figure_captions
    assert get_chart_text is fig.get_chart_text
