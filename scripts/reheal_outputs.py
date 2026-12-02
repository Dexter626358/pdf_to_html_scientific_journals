#!/usr/bin/env python3
"""Повторно применить postprocess к уже сохранённым Docling-результатам.

Не гоняет Docling заново — читает result.json, чистит тексты, перезаписывает
result.md / result.html / result.json.

Пример:
  .\\.venv\\Scripts\\python.exe scripts/reheal_outputs.py 259686 259687 259708 259710
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pdfbench.audit import ChangeLog
from pdfbench.engines.docling_engine import DoclingEngine, _html_body_fragment
from pdfbench.engines.docling_postprocess import (
    bold_figure_captions_in_markdown,
    heal_markdown_formulas,
    number_images_in_text,
    strip_images_keep_captions,
)


def reheal_one(
    stem: str,
    output_root: Path,
    opts: dict,
    *,
    pdf_path: Path | None = None,
) -> None:
    from docling_core.types.doc import DoclingDocument, ImageRefMode

    out_dir = output_root / "docling" / stem
    raw_path = out_dir / "raw.docling.json"
    result_path = out_dir / "result.json"
    if pdf_path is None:
        pdf_path = ROOT / "data" / "input" / f"{stem}.pdf"
    else:
        pdf_path = Path(pdf_path)
    # P06/P08: пересборка только из raw, связанного с текущим PDF.
    # result.json сырьём не считаем (Codex P08.4).
    from pdfbench.manifest import raw_provenance_ok

    if raw_path.is_file() and pdf_path.is_file():
        ok_prov, prov_reason = raw_provenance_ok(out_dir, pdf_path)
        if not ok_prov:
            raise ValueError(
                f"{stem}: raw не связан с текущим PDF ({prov_reason}); "
                "нужен полный convert, не reheal"
            )
        source_path = raw_path
        print("  source: raw.docling.json")
    elif raw_path.is_file() and not pdf_path.is_file():
        raise FileNotFoundError(
            f"{stem}: есть raw.docling.json, но нет PDF для проверки provenance: {pdf_path}"
        )
    else:
        raise FileNotFoundError(
            f"{stem}: raw.docling.json отсутствует — reheal без сырого снимка запрещён "
            f"(старый result.json не является источником). Файл: {result_path}"
        )

    doc = DoclingDocument.model_validate_json(source_path.read_text(encoding="utf-8"))
    changes = ChangeLog(out_dir / "changes.jsonl", document_id=stem, truncate=True)
    DoclingEngine._apply_postprocess(
        doc,
        opts,
        pdf_path,
        changes=changes,
    )

    cleaned = json.dumps(doc.export_to_dict(), ensure_ascii=False, indent=2, default=str)
    (out_dir / "cleaned.json").write_text(cleaned, encoding="utf-8")
    result_path.write_text(cleaned, encoding="utf-8")

    image_dir = out_dir / "images"
    export_images = image_dir.is_dir() and any(image_dir.glob("*"))
    if export_images:
        try:
            doc.save_as_markdown(
                out_dir / "result.md",
                image_mode=ImageRefMode.REFERENCED,
                artifacts_dir=image_dir,
            )
        except Exception:  # noqa: BLE001 — падение save_as_markdown не должно ломать reheal
            (out_dir / "result.md").write_text(
                doc.export_to_markdown(image_placeholder="<!-- image -->"),
                encoding="utf-8",
            )
    else:
        (out_dir / "result.md").write_text(
            doc.export_to_markdown(image_placeholder="<!-- image -->"),
            encoding="utf-8",
        )

    md_path = out_dir / "result.md"
    md_text = md_path.read_text(encoding="utf-8")
    if bool(opts.get("number_images_in_text", True)):
        md_text = number_images_in_text(
            md_text, pattern=str(opts.get("image_text_placeholder", "{n}. img"))
        )
    if bool(opts.get("bold_figure_captions", True)):
        md_text = bold_figure_captions_in_markdown(md_text)
    if bool(opts.get("cleanup_text", True)):
        md_text = heal_markdown_formulas(md_text)
    md_path.write_text(md_text, encoding="utf-8")

    html_full = doc.export_to_html(image_mode=ImageRefMode.PLACEHOLDER)
    html = _html_body_fragment(html_full) if opts.get("html_fragment", True) else html_full
    if bool(opts.get("html_captions_only", True)):
        html = strip_images_keep_captions(
            html, bold_captions=bool(opts.get("bold_figure_captions", True))
        )
    (out_dir / "result.html").write_text(html, encoding="utf-8-sig")

    # P08: обновить manifest; convert сохраняем, correct → stale.
    from pdfbench.manifest import build_manifest_after_local, load_manifest, write_manifest

    previous = load_manifest(out_dir)
    manifest = build_manifest_after_local(
        out_dir=out_dir,
        pdf_path=pdf_path,
        config={"docling": opts, "paths": {}},
        previous=previous,
        preserve_convert=True,
    )
    write_manifest(out_dir, manifest)

    print(f"OK  {stem}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stems", nargs="+", help="stem PDF без .pdf или префикс id")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data" / "output",
    )
    args = parser.parse_args(argv)

    import yaml

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    opts = dict(cfg.get("docling") or {})

    out_root = args.output_dir
    docling_dir = out_root / "docling"
    resolved: list[str] = []
    for stem in args.stems:
        if (docling_dir / stem).is_dir():
            resolved.append(stem)
            continue
        matches = sorted(p.name for p in docling_dir.glob(f"{stem}*") if p.is_dir())
        if not matches:
            print(f"FAIL нет выхода для {stem}", file=sys.stderr)
            return 1
        resolved.extend(matches)

    for stem in resolved:
        reheal_one(stem, out_root, opts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
