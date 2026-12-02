"""Docling engine error handling without loading models."""

from __future__ import annotations

from pathlib import Path

from pdfbench.engines.base import Result
from pdfbench.engines.docling_engine import DoclingEngine
from pdfbench.normalizers import normalize_engine_output


def test_docling_timed_convert_records_load_error(tmp_path: Path) -> None:
    engine = DoclingEngine({"device": "cpu", "docling": {"do_ocr": False}})

    def _boom() -> None:
        raise RuntimeError("simulated load failure")

    engine.load = _boom  # type: ignore[method-assign]
    missing = tmp_path / "no_such.pdf"
    out = tmp_path / "out"
    result = engine.timed_convert(missing, out)
    assert result.status == "error"
    assert result.error is not None
    assert "simulated load failure" in result.error
    meta = out / "meta.json"
    assert meta.exists()
    assert '"status": "error"' in meta.read_text(encoding="utf-8")


def test_docling_convert_without_converter_raises_via_timed(tmp_path: Path) -> None:
    engine = DoclingEngine({"device": "cpu"})
    engine._loaded = True
    engine._converter = None
    out = tmp_path / "out2"
    result = engine.timed_convert(tmp_path / "x.pdf", out)
    assert isinstance(result, Result)
    assert result.status == "error"


def test_p06_raw_snapshot_and_cleaned_stage(tmp_path: Path) -> None:
    """P06: raw.docling.json снимается до постпроцесса, cleaned.json — после."""
    import json

    from docling_core.types.doc import DocItemLabel, DoclingDocument

    doc = DoclingDocument(name="p06")
    doc.add_text(label=DocItemLabel.TEXT, text="Встатье об этом сказано подробно.")
    doc.add_text(label=DocItemLabel.TEXT, text="Второй абзац без дефектов.")

    class _FakeConverter:
        def __init__(self, document: DoclingDocument) -> None:
            self.document = document

        def convert(self, _path: str) -> _FakeConverter:
            return self

    engine = DoclingEngine(
        {"device": "cpu", "docling": {"generate_picture_images": False}}
    )
    engine._converter = _FakeConverter(doc)  # type: ignore[assignment]
    out = tmp_path / "out"
    out.mkdir(parents=True)

    result = engine.convert(tmp_path / "missing.pdf", out)

    assert result.status == "ok"
    raw_text = json.dumps(
        json.loads((out / "raw.docling.json").read_text(encoding="utf-8")),
        ensure_ascii=False,
    )
    cleaned_text = json.dumps(
        json.loads((out / "cleaned.json").read_text(encoding="utf-8")),
        ensure_ascii=False,
    )
    assert "Встатье" in raw_text
    assert "В статье" in cleaned_text
    assert "raw.docling.json" in result.files
    assert "cleaned.json" in result.files

    # P07: применённые правки постпроцесса попали в журнал изменений.
    changes = (out / "changes.jsonl").read_text(encoding="utf-8").splitlines()
    assert changes
    assert any("cleanup_text" in line and "В статье" in line for line in changes)


def test_p06_rebuild_from_raw_keeps_snapshot(tmp_path: Path) -> None:
    """P06: reheal пересобирает cleaned/result из raw и не меняет сам снимок."""
    import hashlib
    import importlib.util
    import json

    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.manifest import build_manifest_after_local, write_manifest

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "reheal_outputs", root / "scripts" / "reheal_outputs.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    doc = DoclingDocument(name="rebuild")
    doc.add_text(label=DocItemLabel.TEXT, text="Встатье об этом сказано подробно.")
    out_dir = tmp_path / "docling" / "sample"
    out_dir.mkdir(parents=True)
    raw_path = out_dir / "raw.docling.json"
    raw_path.write_text(
        json.dumps(doc.export_to_dict(), ensure_ascii=False), encoding="utf-8"
    )
    # Минимальные артефакты + PDF + manifest для provenance P08.
    (out_dir / "cleaned.json").write_text("{}", encoding="utf-8")
    (out_dir / "result.json").write_text("{}", encoding="utf-8")
    (out_dir / "result.md").write_text("#\n", encoding="utf-8")
    (out_dir / "result.html").write_text("<p></p>", encoding="utf-8")
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.1\nsample\ntrailer<<>>\n%%EOF\n")
    opts = {
        "cleanup_text": True,
        "promote_meta_identifiers": True,
        "merge_broken_paragraphs": True,
        "footnotes_to_end": True,
        "number_images_in_text": True,
        "bold_figure_captions": True,
        "html_fragment": True,
        "html_captions_only": True,
        "generate_picture_images": False,
    }
    write_manifest(
        out_dir,
        build_manifest_after_local(
            out_dir=out_dir,
            pdf_path=pdf_path,
            config={"docling": opts},
            engine_version="test",
        ),
    )
    before = hashlib.sha256(raw_path.read_bytes()).hexdigest()

    module.reheal_one("sample", tmp_path, opts, pdf_path=pdf_path)

    # Сырой снимок неизменяем, а cleaned/result собраны из него.
    assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == before
    cleaned = json.loads((out_dir / "cleaned.json").read_text(encoding="utf-8"))
    result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert "В статье" in json.dumps(cleaned, ensure_ascii=False)
    assert "В статье" in json.dumps(result, ensure_ascii=False)
    assert (out_dir / "result.md").exists()


def test_normalize_existing_docling_output() -> None:
    """Smoke: normalize a previously produced Docling directory if present."""
    root = Path(__file__).resolve().parents[1]
    sample = root / "data" / "output" / "docling" / "0367-6765_2026_11__1_Vasilyev"
    if not (sample / "result.md").exists() and not (sample / "result.json").exists():
        return
    cfg = {
        "type_maps": {
            "docling": {
                "paragraph": "paragraph",
                "text": "paragraph",
                "title": "title",
                "section_header": "heading",
            }
        }
    }
    source = str(root / "data" / "input" / f"{sample.name}.pdf")
    doc = normalize_engine_output("docling", sample, cfg, source_pdf=source)
    assert len(doc.blocks) > 0
    assert (sample / "blocks.json").exists()
