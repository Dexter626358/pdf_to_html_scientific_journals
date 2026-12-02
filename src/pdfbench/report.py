"""Build summary reports and optional HTML comparison viewer."""

from __future__ import annotations

import csv
import json
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from pdfbench.text_norm import tokenize
from pdfbench.textlayer import extract_raw_text

logger = logging.getLogger(__name__)

_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_TABLE_RE = re.compile(r"<table\b|\n\|.+\|", re.IGNORECASE)
_FORMULA_RE = re.compile(r"\$\$[^$]+\$\$|(?<!\$)\$(?!\$)[^$\n]+\$(?!\$)")


def _load_meta(meta_path: Path) -> dict[str, Any]:
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _md_stats(md: str) -> dict[str, int]:
    return {
        "text_len": len(md),
        "n_headings": len(_HEADING_RE.findall(md)),
        "n_tables": len(_TABLE_RE.findall(md)),
        "n_formulas": len(_FORMULA_RE.findall(md)),
    }


def _block_stats(blocks_path: Path) -> dict[str, int] | None:
    if not blocks_path.exists():
        return None
    from pdfbench.schema import BlockType, Document

    doc = Document.model_validate_json(blocks_path.read_text(encoding="utf-8"))
    return {
        "n_headings": sum(
            1 for b in doc.blocks if b.type in {BlockType.heading, BlockType.title}
        ),
        "n_tables": sum(1 for b in doc.blocks if b.type == BlockType.table),
        "n_formulas": sum(1 for b in doc.blocks if b.type == BlockType.formula),
    }


def text_layer_overlap(pdf_path: Path, md: str) -> float:
    raw = extract_raw_text(pdf_path)
    ref = tokenize(raw)
    hyp = set(tokenize(md))
    if not ref:
        return 1.0
    hit = sum(1 for t in ref if t in hyp)
    return hit / len(ref)


def collect_rows(
    output_dir: Path,
    input_dir: Path,
    align_dir: Path | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not output_dir.exists():
        return rows

    # Prefer engine↔engine reports over engine↔textlayer for matched/type columns.
    align_index: dict[tuple[str, str], dict[str, Any]] = {}
    if align_dir and align_dir.exists():
        reports = []
        for path in align_dir.glob("*__*__*.json"):
            if path.name.endswith("__disagreements.json"):
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            reports.append(data)
        reports.sort(key=lambda d: 1 if "textlayer" in (d.get("engine_a"), d.get("engine_b")) else 0)
        for data in reports:
            stem = Path(data.get("pdf", "")).stem
            for eng in (data.get("engine_a"), data.get("engine_b")):
                if not eng or eng == "textlayer":
                    continue
                key = (stem, eng)
                # Keep first non-textlayer pair; allow textlayer only as fallback.
                if key not in align_index or "textlayer" in (
                    align_index[key].get("engine_a"),
                    align_index[key].get("engine_b"),
                ):
                    align_index[key] = data

    for eng_dir in sorted(p for p in output_dir.iterdir() if p.is_dir() and not p.name.startswith("_")):
        engine = eng_dir.name
        for pdf_dir in sorted(p for p in eng_dir.iterdir() if p.is_dir()):
            meta_path = pdf_dir / "meta.json"
            if not meta_path.exists():
                continue
            meta = _load_meta(meta_path)
            md_path = pdf_dir / "result.md"
            md = md_path.read_text(encoding="utf-8") if md_path.exists() else ""
            stats = _md_stats(md)
            blocks_path = pdf_dir / "blocks.json"
            block_stats = _block_stats(blocks_path)
            if block_stats is not None:
                stats["n_headings"] = block_stats["n_headings"]
                stats["n_tables"] = block_stats["n_tables"]
                stats["n_formulas"] = block_stats["n_formulas"]
            pages = meta.get("page_count") or 0
            elapsed = float(meta.get("elapsed_sec") or 0)
            sec_per_page = (elapsed / pages) if pages else None
            pdf_path = input_dir / f"{pdf_dir.name}.pdf"
            overlap = None
            if pdf_path.exists() and md:
                overlap = text_layer_overlap(pdf_path, md)

            matched_ratio = None
            text_loss = None
            type_agree = None
            key = (pdf_dir.name, engine)
            if key in align_index:
                ad = align_index[key]
                matched_ratio = ad.get("matched_ratio")
                type_agree = ad.get("type_agreement")
                if ad.get("engine_a") == engine:
                    text_loss = ad.get("text_loss_a")
                elif ad.get("engine_b") == engine:
                    text_loss = ad.get("text_loss_b")

            if text_loss is None and blocks_path.exists() and pdf_path.exists():
                from pdfbench.align import text_loss_ratio
                from pdfbench.schema import Document

                doc = Document.model_validate_json(blocks_path.read_text(encoding="utf-8"))
                text_loss = text_loss_ratio(extract_raw_text(pdf_path), doc.blocks)

            rows.append(
                {
                    "pdf": pdf_dir.name,
                    "engine": engine,
                    "status": meta.get("status"),
                    "elapsed_sec": round(elapsed, 3),
                    "page_count": pages,
                    "sec_per_page": round(sec_per_page, 3) if sec_per_page is not None else "",
                    "text_len": stats["text_len"],
                    "n_headings": stats["n_headings"],
                    "n_tables": stats["n_tables"],
                    "n_formulas": stats["n_formulas"],
                    "text_layer_recall": round(overlap, 4) if overlap is not None else "",
                    "matched_ratio": round(matched_ratio, 4) if matched_ratio is not None else "",
                    "text_loss": round(text_loss, 4) if text_loss is not None else "",
                    "type_agreement": round(type_agree, 4) if type_agree is not None else "",
                    "error": meta.get("error") or "",
                }
            )
    return rows


def write_summary(rows: list[dict[str, Any]], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "summary.csv"
    md_path = output_dir / "summary.md"
    if not rows:
        csv_path.write_text("", encoding="utf-8")
        md_path.write_text("# Summary\n\nNo results.\n", encoding="utf-8")
        return csv_path, md_path

    fields = list(rows[0].keys())
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    # Aggregates
    by_eng: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_eng[r["engine"]].append(r)

    lines = ["# pdf-bench summary", ""]
    lines.append(
        "| pdf | engine | status | time | pages | sec/page | text_len | H | T | F | "
        "text_recall | matched | text_loss | type_agree | error |"
    )
    lines.append("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in rows:
        lines.append(
            "| {pdf} | {engine} | {status} | {elapsed_sec} | {page_count} | {sec_per_page} | "
            "{text_len} | {n_headings} | {n_tables} | {n_formulas} | {text_layer_recall} | "
            "{matched_ratio} | {text_loss} | {type_agreement} | {error} |".format(**r)
        )

    lines.extend(["", "## Aggregates by engine", ""])
    lines.append("| engine | success_rate | mean_sec_per_page | mean_text_recall | mean_text_loss |")
    lines.append("|---|---:|---:|---:|---:|")
    for eng, items in sorted(by_eng.items()):
        ok = sum(1 for x in items if x["status"] == "ok")
        spp = [x["sec_per_page"] for x in items if isinstance(x["sec_per_page"], (int, float))]
        rec = [x["text_layer_recall"] for x in items if isinstance(x["text_layer_recall"], (int, float))]
        loss = [x["text_loss"] for x in items if isinstance(x["text_loss"], (int, float))]
        spp_s = f"{sum(spp) / len(spp):.3f}" if spp else ""
        rec_s = f"{sum(rec) / len(rec):.4f}" if rec else ""
        loss_s = f"{sum(loss) / len(loss):.4f}" if loss else ""
        lines.append(
            f"| {eng} | {ok}/{len(items)} ({ok / len(items):.0%}) | {spp_s} | {rec_s} | {loss_s} |"
        )

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path, md_path


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _render_engine_column(eng: str, pdf_stem: str, output_dir: Path) -> str:
    """Render engine column from blocks.json (with LaTeX) or fallback to result.md."""
    from pdfbench.schema import BlockType, Document

    blocks_path = output_dir / eng / pdf_stem / "blocks.json"
    parts: list[str] = [f'<section class="col" data-engine="{eng}"><h2>{eng}</h2>']
    if blocks_path.exists():
        doc = Document.model_validate_json(blocks_path.read_text(encoding="utf-8"))
        parts.append('<div class="blocks">')
        for block in doc.blocks:
            btype = block.type.value
            page = block.page
            if block.type == BlockType.formula:
                latex = ""
                if block.formula and block.formula.latex:
                    latex = block.formula.latex
                elif block.text:
                    latex = block.text
                latex_esc = _escape_html(latex)
                parts.append(
                    f'<div class="block formula" data-type="{btype}" data-page="{page}">'
                    f'<div class="meta">p{page} · formula</div>'
                    f'<div class="formula">\\[{latex_esc}\\]</div>'
                    f"</div>"
                )
                continue
            if block.type == BlockType.table and block.table and block.table.rows:
                rows_html = []
                for i, row in enumerate(block.table.rows):
                    cell_tag = "th" if i < (block.table.header_rows or 0) else "td"
                    cells = "".join(
                        f"<{cell_tag}>{_escape_html(c)}</{cell_tag}>" for c in row
                    )
                    rows_html.append(f"<tr>{cells}</tr>")
                parts.append(
                    f'<div class="block table" data-type="{btype}" data-page="{page}">'
                    f'<div class="meta">p{page} · table</div>'
                    f'<table>{"".join(rows_html)}</table></div>'
                )
                continue
            text = _escape_html(block.text or "")
            level = f" h{block.level}" if block.level else ""
            parts.append(
                f'<div class="block {btype}{level}" data-type="{btype}" data-page="{page}">'
                f'<div class="meta">p{page} · {btype}</div>'
                f"<div class=\"text\">{text}</div></div>"
            )
        parts.append("</div>")
    else:
        md_path = output_dir / eng / pdf_stem / "result.md"
        md = md_path.read_text(encoding="utf-8") if md_path.exists() else "_(no result)_"
        parts.append(f"<pre>{_escape_html(md)}</pre>")
    parts.append("</section>")
    return "".join(parts)


def build_compare_html(
    pdf_stem: str,
    input_dir: Path,
    output_dir: Path,
    engines: list[str],
) -> Path:
    """Side-by-side viewer with KaTeX formulas and disagreement list."""
    align_dir = output_dir / "_align" / pdf_stem
    disagreements: list[dict[str, Any]] = []
    disc_path = align_dir / "disagreements.json"
    if disc_path.exists():
        raw = json.loads(disc_path.read_text(encoding="utf-8"))
        for group in raw:
            disagreements.extend(group.get("items") or [])

    cols = [_render_engine_column(eng, pdf_stem, output_dir) for eng in engines]
    disc_json = json.dumps(disagreements, ensure_ascii=False)
    pdf_rel = f"../../input/{pdf_stem}.pdf"
    pdf_file = input_dir / f"{pdf_stem}.pdf"

    html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8"/>
<title>compare — {pdf_stem}</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"
  onload="renderMathInElement(document.body, {{
    delimiters: [
      {{left: '$$', right: '$$', display: true}},
      {{left: '\\\\[', right: '\\\\]', display: true}},
      {{left: '$', right: '$', display: false}},
      {{left: '\\\\(', right: '\\\\)', display: false}}
    ],
    throwOnError: false
  }});"></script>
<style>
body {{ font-family: Georgia, serif; margin: 0; background: #f6f4ef; color: #222; }}
header {{ padding: 1rem 1.25rem; background: #1c2b2d; color: #f6f4ef; display:flex; gap:1rem; align-items:center; flex-wrap:wrap; }}
header label {{ font-size: 0.95rem; }}
.grid {{ display: grid; grid-template-columns: repeat({len(engines) + 1}, minmax(280px, 1fr)); gap: 0; min-height: 80vh; }}
.col, .pdf {{ border-right: 1px solid #ccc; padding: 0.75rem; overflow: auto; max-height: 85vh; background: #fff; }}
.col h2 {{ margin-top: 0; font-size: 1rem; }}
.block {{ margin: 0.4rem 0 0.75rem; padding: 0.35rem 0.4rem; border-left: 3px solid #ddd; }}
.block .meta {{ font-size: 0.7rem; color: #777; margin-bottom: 0.2rem; }}
.block.formula {{ border-left-color: #2a6f7a; background: #f3fafb; }}
.block.heading, .block.title {{ border-left-color: #8a4b2e; }}
.block.table {{ border-left-color: #5a6b3a; overflow-x: auto; }}
.block.table table {{ border-collapse: collapse; font-size: 12px; width: 100%; }}
.block.table td, .block.table th {{ border: 1px solid #ccc; padding: 2px 4px; }}
.formula {{ overflow-x: auto; padding: 0.35rem 0; }}
pre {{ white-space: pre-wrap; word-break: break-word; font-family: ui-monospace, Consolas, monospace; font-size: 12px; }}
.disagree {{ background: #ffe2e0; outline: 2px solid #d9534f; }}
#disc-list {{ max-height: 20vh; overflow: auto; background: #fff; margin: 0; padding: 0.5rem 1rem; border-bottom: 1px solid #ccc; }}
#disc-list li {{ margin: 0.25rem 0; font-size: 0.85rem; }}
iframe {{ width: 100%; height: 80vh; border: 0; }}
.only-disc .block {{ opacity: 0.2; }}
.only-disc .block.disagree {{ opacity: 1; }}
</style>
</head>
<body>
<header>
  <strong>pdf-bench compare:</strong> {pdf_stem}
  <label><input type="checkbox" id="only-disc"/> показывать только расхождения</label>
</header>
<ul id="disc-list"></ul>
<div class="grid" id="grid">
  <section class="pdf"><h2>PDF</h2>
    <iframe src="{pdf_file.as_uri() if pdf_file.exists() else pdf_rel}"></iframe>
  </section>
  {''.join(cols)}
</div>
<script>
const disagreements = {disc_json};
const list = document.getElementById('disc-list');
disagreements.slice(0, 200).forEach((d) => {{
  const li = document.createElement('li');
  const a = d.a ? (d.a.type + ': ' + (d.a.text || '').slice(0, 80)) : '—';
  const b = d.b ? (d.b.type + ': ' + (d.b.text || '').slice(0, 80)) : '—';
  li.textContent = `[${{d.reason}}] p${{d.page}} | A: ${{a}} || B: ${{b}}`;
  list.appendChild(li);
}});
document.getElementById('only-disc').addEventListener('change', (e) => {{
  document.getElementById('grid').classList.toggle('only-disc', e.target.checked);
}});
</script>
</body>
</html>
"""
    out = output_dir / "compare.html"
    per = output_dir / "_align" / pdf_stem / "compare.html"
    per.parent.mkdir(parents=True, exist_ok=True)
    per.write_text(html, encoding="utf-8")
    out.write_text(html, encoding="utf-8")
    return out
