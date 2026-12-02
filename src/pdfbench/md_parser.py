"""Parse Markdown into unified Block list."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from pdfbench.schema import Block, BlockType, FormulaData, TableData
from pdfbench.text_norm import normalize_text

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_FENCE_TABLE = re.compile(r"^\|(.+)\|$")
_SEP_ROW = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_DISPLAY_MATH = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
_INLINE_MATH = re.compile(r"(?<!\$)\$(?!\$)(.+?)(?<!\$)\$(?!\$)")
_CAPTION = re.compile(
    r"^(рис\.|рисунок|fig\.|figure|табл\.|таблица|table)\s*[\d.:)]",
    re.IGNORECASE,
)
_PAGE_MARK = re.compile(r"^---\s*PAGE\s+(\d+)\s*---\s*$", re.IGNORECASE)
_HTML_TABLE = re.compile(r"<table\b.*?</table>", re.IGNORECASE | re.DOTALL)
_IMG_TAG = re.compile(r"<img\b[^>]*>.*?</img>|<img\b[^/]*/>", re.IGNORECASE | re.DOTALL)


class _TableHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] = []
        self._cell: list[str] = []
        self._in_cell = False
        self.header_rows = 0
        self._in_thead = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "thead":
            self._in_thead = True
        elif t == "tr":
            self._row = []
        elif t in {"td", "th"}:
            self._in_cell = True
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"td", "th"} and self._in_cell:
            self._row.append("".join(self._cell).strip())
            self._in_cell = False
        elif t == "tr":
            if self._row:
                self.rows.append(self._row)
                if self._in_thead:
                    self.header_rows += 1
            self._row = []
        elif t == "thead":
            self._in_thead = False

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell.append(data)


def _parse_html_table(html: str) -> TableData:
    parser = _TableHTMLParser()
    parser.feed(html)
    header = parser.header_rows if parser.header_rows else (1 if parser.rows else 0)
    return TableData(rows=parser.rows, header_rows=header, html=html)


def _parse_md_table(lines: list[str]) -> TableData:
    rows: list[list[str]] = []
    for i, line in enumerate(lines):
        if i == 1 and _SEP_ROW.match(line.strip()):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)
    return TableData(rows=rows, header_rows=1 if len(rows) > 1 else 0, html=None)


def parse_markdown_blocks(
    markdown: str,
    *,
    default_page: int = 1,
    engine_raw_prefix: str = "md",
) -> list[Block]:
    """Convert Markdown into ordered blocks.

    Page markers of the form ``--- PAGE N ---`` update the current page.
    """
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[Block] = []
    page = default_page
    order = 0
    page_counters: dict[int, int] = {}

    def _next_id(p: int) -> str:
        page_counters[p] = page_counters.get(p, 0) + 1
        return f"p{p}_b{page_counters[p]}"

    def _add(
        btype: BlockType,
        content: str,
        *,
        level: int | None = None,
        table: TableData | None = None,
        formula: FormulaData | None = None,
        raw: str | None = None,
    ) -> None:
        nonlocal order
        order += 1
        blocks.append(
            Block(
                id=_next_id(page),
                page=page,
                type=btype,
                level=level,
                text=normalize_text(content, lowercase=False) if content else "",
                bbox=None,
                reading_order=order,
                table=table,
                formula=formula,
                engine_raw_type=raw or f"{engine_raw_prefix}:{btype.value}",
                confidence=None,
            )
        )

    # Extract HTML tables first, replace with placeholders
    placeholders: dict[str, str] = {}
    def _store_html(match: re.Match[str]) -> str:
        key = f"@@HTMLTABLE{len(placeholders)}@@"
        placeholders[key] = match.group(0)
        return key

    work = _HTML_TABLE.sub(_store_html, text)
    work = _IMG_TAG.sub(lambda m: f"\n{m.group(0)}\n", work)

    lines = work.split("\n")
    i = 0
    buf: list[str] = []

    def flush_para() -> None:
        nonlocal buf
        chunk = "\n".join(buf).strip()
        buf = []
        if not chunk:
            return
        # display math only
        if chunk.startswith("$$") and chunk.endswith("$$") and chunk.count("$$") == 2:
            latex = chunk.strip("$").strip()
            _add(BlockType.formula, latex, formula=FormulaData(latex=latex), raw="md:$$")
            return
        for key, html in placeholders.items():
            if key in chunk:
                before, _, after = chunk.partition(key)
                if before.strip():
                    _emit_text(before.strip())
                _add(
                    BlockType.table,
                    "",
                    table=_parse_html_table(html),
                    raw="md:html_table",
                )
                chunk = after
        chunk = chunk.strip()
        if not chunk:
            return
        _emit_text(chunk)

    def _emit_text(chunk: str) -> None:
        if _CAPTION.match(chunk):
            _add(BlockType.caption, chunk, raw="md:caption")
            return
        # split display math inside paragraph
        parts = _DISPLAY_MATH.split(chunk)
        # parts alternate: text, latex, text, latex...
        for idx, part in enumerate(parts):
            part = part.strip()
            if not part:
                continue
            if idx % 2 == 1:
                _add(
                    BlockType.formula,
                    part,
                    formula=FormulaData(latex=part),
                    raw="md:$$",
                )
            else:
                cleaned = _INLINE_MATH.sub(lambda m: m.group(1), part)
                _add(BlockType.paragraph, cleaned, raw="md:paragraph")

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        page_m = _PAGE_MARK.match(stripped)
        if page_m:
            flush_para()
            page = int(page_m.group(1))
            i += 1
            continue

        if stripped.startswith("@@HTMLTABLE") and stripped.endswith("@@") and stripped in placeholders:
            flush_para()
            _add(
                BlockType.table,
                "",
                table=_parse_html_table(placeholders[stripped]),
                raw="md:html_table",
            )
            i += 1
            continue

        if stripped.lower().startswith("<img"):
            flush_para()
            inner = re.sub(r"</?img[^>]*>", "", stripped, flags=re.IGNORECASE).strip()
            _add(BlockType.figure, inner, raw="md:img")
            i += 1
            continue

        hm = _HEADING.match(stripped)
        if hm:
            flush_para()
            level = len(hm.group(1))
            title = hm.group(2).strip()
            btype = BlockType.title if level == 1 else BlockType.heading
            _add(btype, title, level=level, raw=f"md:h{level}")
            i += 1
            continue

        lm = _LIST.match(line)
        if lm:
            flush_para()
            _add(BlockType.list_item, lm.group(3).strip(), raw="md:list")
            i += 1
            continue

        if _FENCE_TABLE.match(stripped):
            flush_para()
            table_lines = [stripped]
            i += 1
            while i < len(lines) and _FENCE_TABLE.match(lines[i].strip()):
                table_lines.append(lines[i].strip())
                i += 1
            _add(BlockType.table, "", table=_parse_md_table(table_lines), raw="md:table")
            continue

        if stripped.startswith("$$"):
            flush_para()
            math_lines = [stripped]
            if stripped.count("$$") < 2:
                i += 1
                while i < len(lines):
                    math_lines.append(lines[i])
                    if "$$" in lines[i]:
                        break
                    i += 1
            latex = "\n".join(math_lines).replace("$$", "").strip()
            _add(BlockType.formula, latex, formula=FormulaData(latex=latex), raw="md:$$")
            i += 1
            continue

        if not stripped:
            flush_para()
            i += 1
            continue

        buf.append(line)
        i += 1

    flush_para()
    return blocks
