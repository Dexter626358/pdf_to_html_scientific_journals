"""Unified document / block schema (Pydantic v2)."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class BlockType(str, Enum):
    title = "title"
    heading = "heading"
    paragraph = "paragraph"
    list_item = "list_item"
    table = "table"
    figure = "figure"
    caption = "caption"
    formula = "formula"
    footnote = "footnote"
    reference = "reference"
    header_footer = "header_footer"
    other = "other"


class TableData(BaseModel):
    rows: list[list[str]] = Field(default_factory=list)
    header_rows: int = 0
    html: str | None = None


class FormulaData(BaseModel):
    latex: str | None = None
    mathml: str | None = None


class Block(BaseModel):
    id: str
    page: int
    type: BlockType
    level: int | None = None
    text: str = ""
    bbox: list[float] | None = None
    reading_order: int
    table: TableData | None = None
    formula: FormulaData | None = None
    engine_raw_type: str = ""
    confidence: float | None = None


class Document(BaseModel):
    source_pdf: str
    engine: str
    engine_version: str = ""
    page_count: int = 0
    blocks: list[Block] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def model_dump_json_file(self, path: Any) -> None:
        from pathlib import Path

        Path(path).write_text(
            self.model_dump_json(indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
