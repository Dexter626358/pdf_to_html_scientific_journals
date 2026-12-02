from pdfbench.md_parser import parse_markdown_blocks
from pdfbench.schema import BlockType


def test_headings_lists_tables_formulas_captions() -> None:
    md = """
# Title One

## Section

Some paragraph text.

- item a
- item b

| A | B |
|---|---|
| 1 | 2 |

$$E=mc^2$$

Рис. 1. Пример рисунка

--- PAGE 2 ---

Таблица 2. Данные

<table><tr><th>X</th><th>Y</th></tr><tr><td>3</td><td>4</td></td></table>
"""
    blocks = parse_markdown_blocks(md)
    types = [b.type for b in blocks]
    assert BlockType.title in types
    assert BlockType.heading in types
    assert BlockType.paragraph in types
    assert BlockType.list_item in types
    assert types.count(BlockType.table) >= 2
    assert BlockType.formula in types
    assert BlockType.caption in types
    page2 = [b for b in blocks if b.page == 2]
    assert page2
    html_tables = [b for b in blocks if b.table and b.table.html]
    assert html_tables
    assert html_tables[0].table and html_tables[0].table.rows


def test_page_marker_and_ids() -> None:
    md = "--- PAGE 3 ---\n\nHello world\n"
    blocks = parse_markdown_blocks(md)
    assert len(blocks) == 1
    assert blocks[0].page == 3
    assert blocks[0].id.startswith("p3_b")
