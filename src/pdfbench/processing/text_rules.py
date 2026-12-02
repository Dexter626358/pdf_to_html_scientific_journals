"""Text cleanup rules split by content kind (P09).

Prose keeps confirmed scientific notation (Al2O3, Co2+, 10⁻ⁿ with context).
Formula-artifact heals run only for FormulaItem / marked math.
"""

from __future__ import annotations

import re

from pdfbench.processing.formulas import (
    compact_stoichiometry,
    format_chemical_subscripts,
    format_ion_charges,
    heal_formula_artifacts,
    heal_latin_typography,
    heal_scientific_indices,
    heal_scientific_notation,
    strip_formula_enrichment_garbage,
)
from pdfbench.processing.metadata import _INLINE_META_RE
from pdfbench.processing.whitespace import (
    _ACCENT_SPACE_RE,
    _CAPTION_SPLIT_LETTER_RE,
    _FOOTNOTE_REF_RE,
    _GLUED_PREP_RE,
    _HYPHEN_BREAK_RE,
    _SOFT_HYPHEN_RE,
    heal_url_spaces,
    join_false_spaces_lexical,
    join_initial_false_spaces,
    unglue_prepositions_lexical,
    unglue_trailing_prepositions,
)


def _apply_base_and_scientific(text: str, *, for_formula: bool = False) -> str:
    """Hyphens/accents/URL + confirmed in-sentence scientific notation."""
    if not text:
        return text
    out = _SOFT_HYPHEN_RE.sub("", text)
    out = _HYPHEN_BREAK_RE.sub("", out)
    out = _ACCENT_SPACE_RE.sub(lambda m: f"{m.group(1)}\u0301{m.group(2)}", out)
    out = heal_url_spaces(out)
    out = heal_scientific_notation(out)
    out = heal_latin_typography(out)
    # Заряды до нижних индексов оксидов: иначе Co2+ станет Co₂+.
    out = format_ion_charges(out)
    out = compact_stoichiometry(out)
    out = format_chemical_subscripts(out)
    # Проза: без strip_formula_enrichment_garbage и без шаблона √3a₀.
    out = heal_scientific_indices(out, strip_garbage=for_formula)
    return out


def _apply_whitespace_and_meta(text: str) -> str:
    def _meta_repl(match: re.Match[str]) -> str:
        return f"{match.group('pre')}{match.group('post')}"

    out = _INLINE_META_RE.sub(_meta_repl, text)
    out = _GLUED_PREP_RE.sub(r"\1 \2", out)
    out = join_initial_false_spaces(out)
    out = unglue_prepositions_lexical(out)
    out = unglue_trailing_prepositions(out)
    out = join_false_spaces_lexical(out)
    out = _CAPTION_SPLIT_LETTER_RE.sub(r"\1\2\3", out)
    out = _FOOTNOTE_REF_RE.sub(r" [\1].", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = heal_url_spaces(out)
    return out


def clean_prose_text(text: str) -> str:
    """Cleanup for ordinary TextItem / table cells (no formula-artifact heals)."""
    if not text:
        return text
    return _apply_whitespace_and_meta(
        _apply_base_and_scientific(text, for_formula=False)
    )


def clean_formula_text(text: str) -> str:
    """Cleanup for FormulaItem / marked math, including artifact heals."""
    if not text:
        return text
    out = _apply_base_and_scientific(text, for_formula=True)
    out = strip_formula_enrichment_garbage(out)
    out = heal_formula_artifacts(out)
    return _apply_whitespace_and_meta(out)


def clean_text_content(text: str) -> str:
    """Legacy string cleanup: prose + formula-artifact heals (старое поведение).

    Type-aware dispatch живёт в ``cleanup_document_texts`` (prose vs FormulaItem).
    """
    if not text:
        return text
    out = _apply_base_and_scientific(text, for_formula=True)
    out = heal_formula_artifacts(out)
    return _apply_whitespace_and_meta(out)


__all__ = [
    "clean_formula_text",
    "clean_prose_text",
    "clean_text_content",
]
