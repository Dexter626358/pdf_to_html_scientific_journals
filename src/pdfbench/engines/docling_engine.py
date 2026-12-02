"""Docling PDF engine."""

from __future__ import annotations

import json
import logging
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from pdfbench.audit import ChangeLog
from pdfbench.config import resolve_device
from pdfbench.engines.base import Engine, Result
from pdfbench.engines.docling_postprocess import (
    _html_body_fragment,
    _is_literature_header,
    _should_merge_paragraphs,
    attach_chart_texts_to_pictures,
    bold_figure_captions_in_markdown,
    check_tables,
    clean_text_content,
    cleanup_document_texts,
    extract_inline_artifacts,
    heal_markdown_formulas,
    link_figure_captions,
    merge_broken_paragraphs,
    move_footnotes_to_end,
    number_images_in_text,
    promote_meta_identifiers,
    prune_chart_overlay_texts,
    recover_broken_formulas,
    rename_exported_images,
    strip_images_keep_captions,
    unglue_dropcaps_geometric,
    verify_formulas,
)
from pdfbench.manifest import (
    build_manifest_after_local,
    load_manifest,
    raw_provenance_ok,
    sha256_file,
    write_manifest,
)

# Backward-compatible public names (imported by tests / callers).
__all__ = [
    "DoclingEngine",
    "_is_literature_header",
    "_should_merge_paragraphs",
    "clean_text_content",
    "cleanup_document_texts",
    "merge_broken_paragraphs",
    "move_footnotes_to_end",
    "number_images_in_text",
    "prune_chart_overlay_texts",
    "rename_exported_images",
    "strip_images_keep_captions",
]

logger = logging.getLogger(__name__)


class DoclingEngine(Engine):
    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)
        self._converter = None
        self._device = resolve_device(str(config.get("device", "auto")))

    @property
    def name(self) -> str:
        return "docling"

    def load(self) -> None:
        from docling.datamodel.accelerator_options import AcceleratorOptions
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        opts_cfg = self.config.get("docling", {})
        pipeline_options = PdfPipelineOptions()
        pipeline_options.do_ocr = bool(opts_cfg.get("do_ocr", False))
        pipeline_options.do_table_structure = bool(
            opts_cfg.get("do_table_structure", True)
        )
        pipeline_options.do_formula_enrichment = bool(
            opts_cfg.get("do_formula_enrichment", True)
        )
        pipeline_options.generate_picture_images = bool(
            opts_cfg.get("generate_picture_images", True)
        )
        pipeline_options.images_scale = float(opts_cfg.get("images_scale", 2.0))
        pipeline_options.accelerator_options = AcceleratorOptions(
            device=self._device,
        )
        self._converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
            }
        )
        ocr = "вкл" if pipeline_options.do_ocr else "выкл"
        formulas = "вкл" if pipeline_options.do_formula_enrichment else "выкл"
        pics = "вкл" if pipeline_options.generate_picture_images else "выкл"
        logger.info(
            "Docling готов (%s, OCR %s, формулы %s, картинки %s)",
            self._device,
            ocr,
            formulas,
            pics,
        )

    @staticmethod
    def _apply_postprocess(
        doc: Any,
        opts_cfg: dict[str, Any],
        pdf_path: Path | None = None,
        changes: Any | None = None,
        out_dir: Path | None = None,
    ) -> None:
        if bool(opts_cfg.get("filter_chart_text", True)):
            # P14: сначала сохранить текст осей/легенд на рисунке, потом резать.
            if bool(opts_cfg.get("attach_chart_texts", True)):
                attach_chart_texts_to_pictures(doc, changes=changes)
            prune_chart_overlay_texts(doc, changes=changes)
        if bool(opts_cfg.get("promote_meta_identifiers", True)):
            promote_meta_identifiers(doc, changes=changes, pdf_path=pdf_path)
        if bool(opts_cfg.get("cleanup_text", True)):
            cleanup_document_texts(doc, changes=changes)
        if bool(opts_cfg.get("recover_broken_formulas", True)) and pdf_path is not None:
            recover_broken_formulas(doc, pdf_path, changes=changes)
        if bool(opts_cfg.get("unglue_dropcaps_geometric", True)) and pdf_path is not None:
            unglue_dropcaps_geometric(
                doc,
                pdf_path,
                size_ratio=float(opts_cfg.get("dropcap_size_ratio", 1.35)),
                gap_ratio=float(opts_cfg.get("dropcap_gap_ratio", 1.8)),
                changes=changes,
            )
        if bool(opts_cfg.get("extract_inline_artifacts", True)):
            extract_inline_artifacts(doc, changes=changes)
        if bool(opts_cfg.get("merge_broken_paragraphs", True)):
            merge_broken_paragraphs(doc, changes=changes)
        if bool(opts_cfg.get("footnotes_to_end", True)):
            move_footnotes_to_end(doc, changes=changes)
        # Повторный проход: FormulaItem после merge/extract иногда остаётся сырым.
        if bool(opts_cfg.get("cleanup_text", True)):
            cleanup_document_texts(doc, changes=changes)
        # P14: двусторонняя привязка подписей к ближайшим рисункам.
        if bool(opts_cfg.get("link_figure_captions", True)):
            link_figure_captions(doc, changes=changes)
        # P13: сверка таблиц с текстовым слоем — только фиксация дефектов.
        if bool(opts_cfg.get("check_tables", True)) and pdf_path is not None:
            check_tables(doc, pdf_path, changes=changes)
        # P12: финальный шлюз формул — без подтверждения LaTeX не остаётся valid.
        if bool(opts_cfg.get("verify_formulas", True)) and pdf_path is not None:
            verify_formulas(doc, pdf_path, out_dir=out_dir, changes=changes)

    def _write_markdown_and_images(
        self,
        doc: Any,
        out_dir: Path,
        opts_cfg: dict[str, Any],
        *,
        image_dir: Path,
        export_images: bool,
    ) -> None:
        from docling_core.types.doc import ImageRefMode

        if export_images:
            image_dir.mkdir(parents=True, exist_ok=True)
            try:
                doc.save_as_markdown(
                    out_dir / "result.md",
                    image_mode=ImageRefMode.REFERENCED,
                    artifacts_dir=image_dir,
                )
            except Exception as exc:
                logger.warning("Docling: не сохранил артефакты картинок (%s)", exc)
                (out_dir / "result.md").write_text(
                    doc.export_to_markdown(image_placeholder="<!-- image -->"),
                    encoding="utf-8",
                )
            if bool(opts_cfg.get("rename_images", True)):
                file_pattern = str(opts_cfg.get("image_file_pattern", "Img {n}"))
                renamed = rename_exported_images(image_dir, pattern=file_pattern)
                if renamed:
                    logger.info(
                        "Рисунки: %s",
                        ", ".join(p.name for p in renamed),
                    )
        else:
            (out_dir / "result.md").write_text(
                doc.export_to_markdown(image_placeholder="<!-- image -->"),
                encoding="utf-8",
            )

        md_path = out_dir / "result.md"
        md_text = md_path.read_text(encoding="utf-8")
        if bool(opts_cfg.get("number_images_in_text", True)):
            placeholder = str(opts_cfg.get("image_text_placeholder", "{n}. img"))
            md_text = number_images_in_text(md_text, pattern=placeholder)
        if bool(opts_cfg.get("bold_figure_captions", True)):
            md_text = bold_figure_captions_in_markdown(md_text)
        if bool(opts_cfg.get("cleanup_text", True)):
            md_text = heal_markdown_formulas(md_text)
        md_path.write_text(md_text, encoding="utf-8")

    def _write_html(self, doc: Any, out_dir: Path, opts_cfg: dict[str, Any]) -> None:
        from docling_core.types.doc import ImageRefMode

        # Картинки в HTML не встраиваем — только подписи при html_captions_only.
        html_full = doc.export_to_html(image_mode=ImageRefMode.PLACEHOLDER)
        if bool(opts_cfg.get("html_fragment", True)):
            html = _html_body_fragment(html_full)
        else:
            html = html_full
        if bool(opts_cfg.get("html_captions_only", True)):
            html = strip_images_keep_captions(
                html,
                bold_captions=bool(opts_cfg.get("bold_figure_captions", True)),
            )
        # utf-8-sig (BOM): Windows Explorer preview detects Cyrillic without <meta charset>
        (out_dir / "result.html").write_text(html, encoding="utf-8-sig")

    def _export_postprocess_outputs(
        self,
        doc: Any,
        out_dir: Path,
        opts_cfg: dict[str, Any],
        *,
        raw_path: Path,
    ) -> dict[str, str]:
        data = doc.export_to_dict()
        cleaned_path = out_dir / "cleaned.json"
        cleaned_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )

        image_dir = out_dir / "images"
        export_images = bool(opts_cfg.get("generate_picture_images", True))
        self._write_markdown_and_images(
            doc,
            out_dir,
            opts_cfg,
            image_dir=image_dir,
            export_images=export_images,
        )
        self._write_html(doc, out_dir, opts_cfg)

        (out_dir / "result.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        files = {
            "raw.docling.json": str(raw_path),
            "cleaned.json": str(cleaned_path),
            "changes.jsonl": str(out_dir / "changes.jsonl"),
            "result.md": str(out_dir / "result.md"),
            "result.html": str(out_dir / "result.html"),
            "result.json": str(out_dir / "result.json"),
        }
        if export_images and image_dir.is_dir() and any(image_dir.glob("*")):
            files["images"] = str(image_dir)
        return files

    def _page_count(self, doc: Any, pdf_path: Path) -> int | None:
        page_count = len(getattr(doc, "pages", {}) or {})
        if page_count:
            return page_count
        try:
            import pymupdf

            return len(pymupdf.open(pdf_path))
        except Exception:
            return None

    def _engine_version(self) -> str:
        try:
            return version("docling")
        except PackageNotFoundError:
            return "unknown"

    def rebuild_from_raw(self, pdf_path: Path, out_dir: Path) -> Result:
        """P08: пересобрать postprocess из проверенного raw без вызова Docling convert."""
        from docling_core.types.doc import DoclingDocument

        out_dir = Path(out_dir)
        pdf_path = Path(pdf_path)
        raw_path = out_dir / "raw.docling.json"
        ok, reason = raw_provenance_ok(out_dir, pdf_path)
        if not ok:
            raise ValueError(f"rebuild_from_raw отказан: {reason}")

        raw_sha_before = sha256_file(raw_path)
        doc = DoclingDocument.model_validate_json(
            raw_path.read_text(encoding="utf-8")
        )
        opts_cfg = self.config.get("docling", {})
        changes = ChangeLog(
            out_dir / "changes.jsonl", document_id=pdf_path.stem, truncate=True
        )
        self._apply_postprocess(
            doc, opts_cfg, pdf_path=pdf_path, changes=changes, out_dir=out_dir
        )
        files = self._export_postprocess_outputs(
            doc, out_dir, opts_cfg, raw_path=raw_path
        )

        if sha256_file(raw_path) != raw_sha_before:
            raise RuntimeError("raw.docling.json изменился при пересборке postprocess")

        eng_ver = self._engine_version()
        previous = load_manifest(out_dir)
        manifest = build_manifest_after_local(
            out_dir=out_dir,
            pdf_path=pdf_path,
            config=self.config,
            device=self._device,
            engine_version=eng_ver,
            previous=previous,
            preserve_convert=True,
        )
        write_manifest(out_dir, manifest)
        files["manifest.json"] = str(out_dir / "manifest.json")

        result = Result(
            status="ok",
            elapsed_sec=0.0,
            files=files,
            page_count=self._page_count(doc, pdf_path),
            device=self._device,
            engine_version=eng_ver,
        )
        result.write_meta(out_dir)
        return result

    def convert(self, pdf_path: Path, out_dir: Path) -> Result:
        assert self._converter is not None
        conv = self._converter.convert(str(pdf_path))
        doc = conv.document
        opts_cfg = self.config.get("docling", {})

        # P06: неизменяемый сырой снимок Docling — до любого постпроцесса.
        raw_path = out_dir / "raw.docling.json"
        raw_path.write_text(
            json.dumps(doc.export_to_dict(), ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )

        # P07: журнал изменений постпроцесса (перезаписывается при пересборке).
        changes = ChangeLog(
            out_dir / "changes.jsonl", document_id=pdf_path.stem, truncate=True
        )
        self._apply_postprocess(
            doc, opts_cfg, pdf_path=pdf_path, changes=changes, out_dir=out_dir
        )
        files = self._export_postprocess_outputs(
            doc, out_dir, opts_cfg, raw_path=raw_path
        )

        eng_ver = self._engine_version()
        result = Result(
            status="ok",
            elapsed_sec=0.0,
            files=files,
            page_count=self._page_count(doc, pdf_path),
            device=self._device,
            engine_version=eng_ver,
        )
        result.write_meta(out_dir)
        # P08: отпечатки входов и статусы этапов convert/postprocess.
        if pdf_path.is_file():
            manifest = build_manifest_after_local(
                out_dir=out_dir,
                pdf_path=pdf_path,
                config=self.config,
                device=self._device,
                engine_version=eng_ver,
            )
            write_manifest(out_dir, manifest)
            files["manifest.json"] = str(out_dir / "manifest.json")
            result.files = files
            result.write_meta(out_dir)
        return result
