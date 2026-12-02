"""P09: дымовые тесты тематических модулей processing.*."""

from __future__ import annotations

from pdfbench.processing import figures, formulas, metadata, paragraphs, whitespace
from pdfbench.processing.tables import cleanup_table_cells


def test_module_public_surfaces() -> None:
    assert callable(formulas.heal_scientific_notation)
    assert callable(formulas.classify_formula_text)
    assert callable(whitespace.unglue_prepositions_lexical)
    assert callable(whitespace.heal_url_spaces)
    assert callable(figures.prune_chart_overlay_texts)
    assert callable(figures.bold_figure_captions_in_markdown)
    assert callable(metadata.promote_meta_identifiers)
    assert callable(metadata.extract_inline_artifacts)
    assert callable(paragraphs.merge_broken_paragraphs)
    assert callable(paragraphs.move_footnotes_to_end)
    assert callable(cleanup_table_cells)


def test_modules_do_not_import_facade() -> None:
    import pdfbench.processing.formulas as f
    import pdfbench.processing.pipeline as p
    import pdfbench.processing.whitespace as w

    for mod in (f, w, p):
        assert "docling_postprocess" not in getattr(mod, "__file__", "")
        src = open(mod.__file__, encoding="utf-8").read()
        assert "engines.docling_postprocess" not in src


def test_thematic_modules_own_implementations() -> None:
    """P09: реализации живут в тематических модулях, а не реэкспортируются из _impl."""
    assert formulas.heal_scientific_indices.__module__ == "pdfbench.processing.formulas"
    assert whitespace.unglue_dropcaps_geometric.__module__ == (
        "pdfbench.processing.whitespace"
    )
    assert figures.prune_chart_overlay_texts.__module__ == "pdfbench.processing.figures"
    assert metadata.extract_inline_artifacts.__module__ == "pdfbench.processing.metadata"
    # paragraphs остаются за DeepSeek/P10 — helper-join пока в _impl.
    assert paragraphs._paragraph_join.__module__ == "pdfbench.processing._impl"
