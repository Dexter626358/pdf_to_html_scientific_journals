"""Factory and CLI engine selection (Docling-only)."""

from __future__ import annotations

import pytest
import typer

from pdfbench.cli import _parse_engines
from pdfbench.engines import SUPPORTED_ENGINES, get_engine_factory
from pdfbench.normalizers import SUPPORTED_NORMALIZERS, get_normalizer


def test_supported_engines_docling_only() -> None:
    assert SUPPORTED_ENGINES == ("docling",)
    assert SUPPORTED_NORMALIZERS == ("docling",)


def test_get_engine_factory_docling() -> None:
    factory = get_engine_factory("docling")
    from pdfbench.engines.docling_engine import DoclingEngine

    assert factory is DoclingEngine


def test_get_engine_factory_rejects_removed() -> None:
    for name in ("marker", "nano_ocr", "nano-ocr", "surya"):
        with pytest.raises(KeyError, match="Supported"):
            get_engine_factory(name)


def test_get_normalizer_rejects_removed() -> None:
    for name in ("marker", "nano_ocr"):
        with pytest.raises(KeyError, match="Supported"):
            get_normalizer(name, {})


def test_parse_engines_default() -> None:
    assert _parse_engines(None, {}) == ["docling"]
    assert _parse_engines(None, {"engines": ["docling"]}) == ["docling"]


def test_parse_engines_accepts_docling() -> None:
    assert _parse_engines("docling", {}) == ["docling"]
    assert _parse_engines("Docling", {}) == ["docling"]


def test_parse_engines_rejects_removed() -> None:
    with pytest.raises(typer.BadParameter, match="только Docling"):
        _parse_engines("marker", {})
    with pytest.raises(typer.BadParameter, match="nano_ocr"):
        _parse_engines("docling,nano_ocr", {})
