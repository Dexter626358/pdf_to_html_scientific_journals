"""Normalizer base class."""

from __future__ import annotations

import abc
from pathlib import Path
from typing import Any

from pdfbench.schema import BlockType, Document


class Normalizer(abc.ABC):
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.type_map: dict[str, str] = (
            config.get("type_maps", {}).get(self.engine_name, {}) or {}
        )
        self.warnings: list[str] = []

    @property
    @abc.abstractmethod
    def engine_name(self) -> str:
        raise NotImplementedError

    @abc.abstractmethod
    def normalize(self, out_dir: Path, *, source_pdf: str) -> Document:
        raise NotImplementedError

    def map_type(self, raw: str) -> BlockType:
        key = raw.strip()
        mapped = self.type_map.get(key) or self.type_map.get(key.lower())
        if mapped is None:
            self.warnings.append(f"Unknown type '{raw}' → other")
            return BlockType.other
        try:
            return BlockType(mapped)
        except ValueError:
            self.warnings.append(f"Invalid mapped type '{mapped}' for '{raw}' → other")
            return BlockType.other
