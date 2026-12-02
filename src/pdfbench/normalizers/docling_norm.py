"""Normalize Docling result.json / DoclingDocument dict to unified blocks."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from pdfbench.normalizers.base import Normalizer
from pdfbench.schema import Block, BlockType, Document, FormulaData, TableData
from pdfbench.text_norm import normalize_text

logger = logging.getLogger(__name__)


def _page_heights(data: dict[str, Any]) -> dict[int, float]:
    heights: dict[int, float] = {}
    pages = data.get("pages") or {}
    if isinstance(pages, dict):
        for key, page in pages.items():
            try:
                pno = int(key)
            except (TypeError, ValueError):
                pno = int(page.get("page_no") or 0)
            size = page.get("size") or {}
            h = size.get("height") or size.get("h")
            if h:
                heights[pno] = float(h)
    return heights


def _bbox_to_topleft(
    bbox: dict[str, Any] | list[float] | None,
    page_height: float | None,
) -> list[float] | None:
    if bbox is None:
        return None
    if isinstance(bbox, list) and len(bbox) == 4:
        return [float(x) for x in bbox]
    if not isinstance(bbox, dict):
        return None
    l = float(bbox.get("l", bbox.get("x0", 0)))
    r = float(bbox.get("r", bbox.get("x1", l)))
    t = float(bbox.get("t", bbox.get("y1", 0)))
    b = float(bbox.get("b", bbox.get("y0", t)))
    origin = str(bbox.get("coord_origin", "BOTTOMLEFT")).upper()
    if origin == "BOTTOMLEFT" and page_height:
        # Docling BOTTOMLEFT: t is top from bottom, b is bottom from bottom
        y0 = page_height - t
        y1 = page_height - b
        return [l, min(y0, y1), r, max(y0, y1)]
    # TOPLEFT: t is top from top, b is bottom from top
    return [l, min(t, b), r, max(t, b)]


class DoclingNormalizer(Normalizer):
    @property
    def engine_name(self) -> str:
        return "docling"

    def normalize(self, out_dir: Path, *, source_pdf: str) -> Document:
        self.warnings = []
        out_dir = Path(out_dir)
        json_path = out_dir / "result.json"
        meta_path = out_dir / "meta.json"
        engine_version = ""
        page_count = 0
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            engine_version = str(meta.get("engine_version") or "")
            page_count = int(meta.get("page_count") or 0)

        if not json_path.exists():
            self.warnings.append("result.json missing; falling back to result.md")
            from pdfbench.md_parser import parse_markdown_blocks

            md = (out_dir / "result.md").read_text(encoding="utf-8") if (out_dir / "result.md").exists() else ""
            blocks = parse_markdown_blocks(md)
            return Document(
                source_pdf=source_pdf,
                engine=self.engine_name,
                engine_version=engine_version,
                page_count=page_count,
                blocks=blocks,
                warnings=self.warnings,
            )

        data = json.loads(json_path.read_text(encoding="utf-8"))
        heights = _page_heights(data)
        blocks: list[Block] = []
        order = 0
        page_counters: dict[int, int] = {}

        def _id(page: int) -> str:
            page_counters[page] = page_counters.get(page, 0) + 1
            return f"p{page}_b{page_counters[page]}"

        # Prefer body iteration if present
        body = data.get("body") or {}
        children_refs = body.get("children") if isinstance(body, dict) else None

        def handle_item(item: dict[str, Any], raw_label: str) -> None:
            nonlocal order
            prov_list = item.get("prov") or []
            page = 1
            bbox = None
            if prov_list:
                prov = prov_list[0]
                page = int(prov.get("page_no") or 1)
                bbox = _bbox_to_topleft(prov.get("bbox"), heights.get(page))
            label = item.get("label") or item.get("self_ref") or raw_label
            btype = self.map_type(str(label))
            text = item.get("text") or item.get("orig") or ""
            if isinstance(text, dict):
                text = text.get("text") or ""
            text = normalize_text(str(text), lowercase=False)

            table = None
            formula = None
            level = None
            if btype == BlockType.heading:
                level = int(item.get("level") or 2)
            if btype == BlockType.title:
                level = 1
            if btype == BlockType.table:
                rows = []
                data_table = item.get("data") or {}
                grid = data_table.get("grid") or data_table.get("table_cells") or []
                if grid and isinstance(grid[0], list):
                    for row in grid:
                        rows.append(
                            [
                                normalize_text(
                                    str(c.get("text") if isinstance(c, dict) else c),
                                    lowercase=False,
                                )
                                for c in row
                            ]
                        )
                table = TableData(rows=rows, header_rows=1 if rows else 0)
                text = text or ""
            if btype == BlockType.formula:
                # After do_formula_enrichment, `text` holds LaTeX; `orig` is flat PDF text.
                latex_raw = item.get("text") or item.get("orig") or text
                latex_s = str(latex_raw or "").strip()
                if latex_s in {"", "<!-- formula-not-decoded -->"}:
                    latex_s = str(item.get("orig") or text or "").strip() or None
                else:
                    # Strip optional math delimiters from enrichment output.
                    if latex_s.startswith("$$") and latex_s.endswith("$$"):
                        latex_s = latex_s[2:-2].strip()
                    elif latex_s.startswith("$") and latex_s.endswith("$"):
                        latex_s = latex_s[1:-1].strip()
                formula = FormulaData(latex=latex_s)
                text = latex_s or text

            order += 1
            blocks.append(
                Block(
                    id=_id(page),
                    page=page,
                    type=btype,
                    level=level,
                    text=text,
                    bbox=bbox,
                    reading_order=order,
                    table=table,
                    formula=formula,
                    engine_raw_type=str(label),
                )
            )

        # Collect from typed lists (Docling export_to_dict layout)
        for key, default_label in (
            ("texts", "text"),
            ("tables", "table"),
            ("pictures", "picture"),
            ("key_value_items", "other"),
            ("form_items", "other"),
        ):
            for item in data.get(key) or []:
                if not isinstance(item, dict):
                    continue
                label = item.get("label") or default_label
                handle_item(item, str(label))

        if not blocks and children_refs:
            self.warnings.append("Empty typed lists; body children present but unresolved")

        if not page_count:
            page_count = max((b.page for b in blocks), default=0)

        # Stable reading order: by page then original order already sequential
        return Document(
            source_pdf=source_pdf,
            engine=self.engine_name,
            engine_version=engine_version,
            page_count=page_count,
            blocks=blocks,
            warnings=list(dict.fromkeys(self.warnings)),
        )
