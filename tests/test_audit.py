"""P07: журнал изменений changes.jsonl."""

from __future__ import annotations

from pathlib import Path

from pdfbench.audit import RECORD_FIELDS, ChangeLog, record_correction_report
from pdfbench.correction.schemas import CorrectionRecord, CorrectionsReport


def test_changelog_writes_required_fields(tmp_path: Path) -> None:
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="doc")
    log.record(
        stage="postprocess",
        rule_id="cleanup_text",
        decision="applied",
        old="Встатье",
        new="В статье",
        block_id="#/texts/1",
        page_no=2,
    )
    rows = log.read()
    assert len(rows) == 1
    assert set(RECORD_FIELDS) <= set(rows[0])
    assert rows[0]["document_id"] == "doc"
    assert rows[0]["decision"] == "applied"
    assert rows[0]["page_no"] == 2
    assert rows[0]["timestamp"]


def test_changelog_truncate(tmp_path: Path) -> None:
    path = tmp_path / "changes.jsonl"
    ChangeLog(path, "doc").record(stage="s", rule_id="r", decision="applied")
    assert ChangeLog(path, "doc").read() != []
    assert ChangeLog(path, "doc", truncate=True).read() == []


def test_cleanup_records_only_changed_items(tmp_path: Path) -> None:
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.engines.docling_postprocess import cleanup_document_texts

    doc = DoclingDocument(name="p07")
    doc.add_text(label=DocItemLabel.TEXT, text="Встатье об этом сказано подробно.")
    doc.add_text(label=DocItemLabel.TEXT, text="Второй абзац без дефектов.")

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p07")
    assert cleanup_document_texts(doc, changes=log) >= 1

    rows = log.read()
    assert any(row["old"] == "Встатье об этом сказано подробно." for row in rows)
    assert all(row["old"] != "Второй абзац без дефектов." for row in rows)
    assert all(set(RECORD_FIELDS) <= set(row) for row in rows)


def test_correction_records_applied_and_rejected(tmp_path: Path) -> None:
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="doc")
    report = CorrectionsReport(source="x", model="m", prompt_version="v")
    report.dry_run = False
    report.applied.append(
        CorrectionRecord(
            block_id="#/texts/1",
            operation="replace",
            category="missing_space",
            confidence=0.9,
            old="поту",
            new="по ту",
        )
    )
    report.rejected.append(
        CorrectionRecord(
            block_id="#/texts/2",
            operation="replace",
            category="ocr_typo",
            confidence=0.9,
            old="a",
            new="b",
            reason="old not found",
        )
    )

    assert record_correction_report(log, report) == 2
    rows = log.read()
    assert {row["decision"] for row in rows} == {"applied", "rejected"}
    assert any(row["reason"] == "old not found" for row in rows)
    assert all(row["stage"] == "correction" for row in rows)


def test_merge_records_joined_paragraph(tmp_path: Path) -> None:
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.engines.docling_postprocess import merge_broken_paragraphs

    doc = DoclingDocument(name="p07-merge")
    doc.add_text(label=DocItemLabel.TEXT, text="об-")
    doc.add_text(label=DocItemLabel.TEXT, text="разцов")

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p07")
    assert merge_broken_paragraphs(doc, changes=log) == 1
    row = log.read()[0]
    assert row["rule_id"] == "merge_paragraphs"
    assert row["new"] == "образцов"
    assert row["old"] == "об-\nразцов"


def test_dry_run_records_proposed_not_applied(tmp_path: Path) -> None:
    """P07: при dry-run кандидаты в журнале — proposed, а не applied."""
    log = ChangeLog(tmp_path / "changes.jsonl", document_id="doc")
    report = CorrectionsReport(source="x", model="m", prompt_version="v")
    report.dry_run = True
    report.applied.append(
        CorrectionRecord(
            block_id="#/texts/1",
            operation="replace",
            category="missing_space",
            confidence=0.9,
            old="поту",
            new="по ту",
        )
    )

    record_correction_report(log, report)
    rows = log.read()
    assert rows
    assert all(row["decision"] == "proposed" for row in rows)
    assert not any(row["decision"] == "applied" for row in rows)


def test_structural_meta_records_deleted_and_added(tmp_path: Path) -> None:
    """P07: перенос метаданных пишется по блокам (deleted + added)."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.engines.docling_postprocess import promote_meta_identifiers

    doc = DoclingDocument(name="p07-meta")
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="Индекс УДК 537.622 Код ГРНТИ 29.19 DOI: 10.31857/S0015323024010042",
    )

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p07")
    assert promote_meta_identifiers(doc, changes=log) >= 1

    rows = log.read()
    decisions = {row["decision"] for row in rows}
    assert "deleted" in decisions
    assert "added" in decisions
    assert all(row["block_id"] for row in rows if row["decision"] == "deleted")
    assert any(row["new"].startswith("Индекс УДК") for row in rows)


def test_extract_inline_artifacts_records_source_and_added(tmp_path: Path) -> None:
    """P07: извлечённый фрагмент — исходный блок (applied) + добавленный (added)."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.engines.docling_postprocess import extract_inline_artifacts

    doc = DoclingDocument(name="p07-art")
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="Автор статьи E-mail: user@example.org продолжил работу",
    )

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p07")
    assert extract_inline_artifacts(doc, changes=log) == 1

    rows = log.read()
    assert {row["decision"] for row in rows} == {"applied", "added"}
    assert any(row["new"] == "E-mail: user@example.org" for row in rows)
    assert any(
        row["old"].startswith("Автор статьи E-mail") and "user@example.org" not in row["new"]
        for row in rows
    )


def test_move_footnotes_records_position(tmp_path: Path) -> None:
    """P07: сноска пишется с позицией до и после переноса."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.engines.docling_postprocess import move_footnotes_to_end

    doc = DoclingDocument(name="p07-foot")
    doc.add_text(label=DocItemLabel.TEXT, text="Первый абзац.")
    doc.add_text(label=DocItemLabel.FOOTNOTE, text="1. Сноска внизу страницы.")
    doc.add_text(label=DocItemLabel.TEXT, text="Второй абзац после сноски.")
    doc.add_text(label=DocItemLabel.SECTION_HEADER, text="ЛИТЕРАТУРА")

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p07")
    assert move_footnotes_to_end(doc, changes=log) == 1

    row = log.read()[0]
    assert row["rule_id"] == "move_footnotes_to_end"
    assert row["decision"] == "moved"
    assert row["old"] == "1. Сноска внизу страницы."
    assert "before: index=" in row["evidence"]
    assert "after: index=" in row["evidence"]
    assert "destination=before_literature" in row["evidence"]

    # Порядок реально изменился: сноска теперь после второго абзаца.
    texts = [
        item.text for item, _level in doc.iterate_items() if hasattr(item, "text")
    ]
    assert texts.index("Второй абзац после сноски.") < texts.index(
        "1. Сноска внизу страницы."
    )


def test_identical_footnotes_distinguished_by_positions(tmp_path: Path) -> None:
    """P07: одинаковые сноски различаются старыми/новыми позициями в журнале."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.engines.docling_postprocess import move_footnotes_to_end

    doc = DoclingDocument(name="p07-foot2")
    doc.add_text(label=DocItemLabel.TEXT, text="Абзац до сносок.")
    doc.add_text(label=DocItemLabel.FOOTNOTE, text="Сноска без номера.")
    doc.add_text(label=DocItemLabel.FOOTNOTE, text="Сноска без номера.")
    doc.add_text(label=DocItemLabel.TEXT, text="Абзац после сносок.")

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p07")
    assert move_footnotes_to_end(doc, changes=log) == 2

    rows = log.read()
    assert len(rows) == 2
    assert rows[0]["evidence"] != rows[1]["evidence"]


def test_unglue_dropcaps_records_text_before_after(
    tmp_path: Path, monkeypatch,
) -> None:
    """P07: буквица пишется с текстом до и после."""
    import pymupdf
    from docling_core.types.doc import (
        BoundingBox,
        CoordOrigin,
        DocItemLabel,
        DoclingDocument,
        ProvenanceItem,
    )

    # P09: патчим whitespace — там резолвятся внутренние хелперы функции.
    from pdfbench.processing import whitespace as ws

    pdf_path = tmp_path / "x.pdf"
    pdf = pymupdf.open()
    pdf.new_page()
    pdf.save(pdf_path)
    pdf.close()

    doc = DoclingDocument(name="p07-drop")
    prov = ProvenanceItem(
        page_no=1,
        bbox=BoundingBox(l=10, t=800, r=200, b=780, coord_origin=CoordOrigin.BOTTOMLEFT),
        charspan=(0, 20),
    )
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="Встатье об этом сказано.",
        prov=prov,
    )

    monkeypatch.setattr(ws, "_load_pdf_char_boxes", lambda path: {1: []})
    monkeypatch.setattr(
        ws, "_leading_word_char_boxes", lambda chars, bbox, word: [("В", 0, 0, 1, 1, 20)]
    )
    monkeypatch.setattr(
        ws, "geometry_suggests_prep_split", lambda boxes, **kwargs: True
    )

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p07")
    assert ws.unglue_dropcaps_geometric(doc, pdf_path, changes=log) == 1

    row = log.read()[0]
    assert row["rule_id"] == "unglue_dropcaps_geometric"
    assert row["old"] == "Встатье об этом сказано."
    assert row["new"] == "В статье об этом сказано."
    assert row["page_no"] == 1
