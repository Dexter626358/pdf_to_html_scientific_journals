"""P09: граница проза ↔ формулы ↔ ячейки таблицы на уровне cleanup_document_texts."""

from __future__ import annotations

from docling_core.types.doc import DocItemLabel, DoclingDocument, FormulaItem

from pdfbench.audit import ChangeLog
from pdfbench.engines.docling_postprocess import (
    EXPECTED_ENERGY_FUNCTIONAL_W,
    clean_text_content,
    cleanup_document_texts,
    heal_formula_artifacts,
)
from pdfbench.processing.formulas import classify_formula_text
from pdfbench.processing.text_rules import clean_formula_text, clean_prose_text


def test_facade_imports_still_work() -> None:
    assert callable(clean_text_content)
    assert callable(cleanup_document_texts)
    assert "V_i" in EXPECTED_ENERGY_FUNCTIONAL_W


def test_prose_keeps_scientific_notation_and_ranges() -> None:
    assert "10–15" in clean_prose_text("масса ≈ 10–15 кг")
    assert "XL7" in clean_prose_text("MPMS SQUID XL7")
    assert "\\Omega" in clean_prose_text("R = 5 \\Omega")
    # Подтверждённые химические обозначения в предложении сохраняются/нормализуются.
    assert "Al₂O₃" in clean_prose_text("оксид Al2O3 получен") or "Al2O3" in clean_prose_text(
        "оксид Al2O3 получен"
    )
    assert "Co²⁺" in clean_prose_text("ион Co2+") or "Co2+" in clean_prose_text("ион Co2+")


def test_prose_does_not_apply_formula_artifact_templates() -> None:
    garbage = "W = ∑∫ мусор формула"
    prose = clean_prose_text(garbage)
    assert EXPECTED_ENERGY_FUNCTIONAL_W not in prose
    # heal_formula_artifacts сам по себе тоже не подставляет шаблон (P02),
    # но prose path его не вызывает.
    assert heal_formula_artifacts(garbage) != EXPECTED_ENERGY_FUNCTIONAL_W


def test_cleanup_document_texts_dispatches_by_block_type(tmp_path) -> None:
    from types import SimpleNamespace

    doc = DoclingDocument(name="p09-boundaries")
    doc.add_text(label=DocItemLabel.TEXT, text="масса ≈ 10–15 кг и Al2O3")
    formula = doc.add_text(
        label=DocItemLabel.FORMULA,
        text="a = 1 0 - 7 garbage",
    )
    assert isinstance(formula, FormulaItem) or "formula" in str(formula.label).lower()

    # Минимальная таблица без полной валидации Docling TableCell.
    cell = SimpleNamespace(text="ячейка Al2O3 и 10–15")
    table = SimpleNamespace(
        self_ref="#/tables/0",
        data=SimpleNamespace(grid=[[cell]]),
        prov=[],
    )
    doc.tables.append(table)  # type: ignore[arg-type]

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p09")
    changed = cleanup_document_texts(doc, changes=log)
    assert changed >= 0

    prose_item = next(
        it for it in doc.texts if getattr(it, "label", None) == DocItemLabel.TEXT
    )
    assert "10–15" in (prose_item.text or "")

    # Ячейка — prose path, диапазон не превращается в степень.
    assert "10–15" in cell.text

    rows = log.read()
    assert all(row["stage"] == "postprocess" for row in rows)


def test_formula_path_classifies_suspicious() -> None:
    junk = "∫∑∂ broken latex {{{"
    cleaned = clean_formula_text(junk)
    assert classify_formula_text(cleaned) in {"valid", "suspicious"}


def test_superstructure_fragment_contract_prose_formula_cell(tmp_path) -> None:
    """Один фрагмент в прозе / формуле / ячейке — без ложных √3a₀ (Codex P09)."""
    from types import SimpleNamespace

    from pdfbench.processing.formulas import (
        FORMULA_STATUS_SUSPICIOUS,
        FORMULA_STATUS_VALID,
        get_formula_status,
    )

    fragment = "Получена сверхструктура 3a₀ × 3a₀."
    assert clean_prose_text(fragment) == fragment
    assert "√" not in clean_prose_text(fragment)

    formula_cleaned = clean_formula_text(fragment)
    assert formula_cleaned == fragment
    assert "√" not in formula_cleaned
    assert classify_formula_text(formula_cleaned) in {
        FORMULA_STATUS_VALID,
        FORMULA_STATUS_SUSPICIOUS,
    }

    # Однозначные нормализации химии в прозе.
    assert clean_prose_text("оксид Al2O3 получен") == "оксид Al₂O₃ получен"
    assert clean_prose_text("ион Co2+") == "ион Co²⁺"

    doc = DoclingDocument(name="p09-superstructure")
    doc.add_text(label=DocItemLabel.TEXT, text=fragment)
    formula = doc.add_text(label=DocItemLabel.FORMULA, text=fragment)
    cell = SimpleNamespace(text=fragment)
    table = SimpleNamespace(
        self_ref="#/tables/0",
        data=SimpleNamespace(grid=[[cell]]),
        prov=[],
    )
    doc.tables.append(table)  # type: ignore[arg-type]

    log = ChangeLog(tmp_path / "changes.jsonl", document_id="p09-ss")
    cleanup_document_texts(doc, changes=log)

    prose_item = next(
        it for it in doc.texts if getattr(it, "label", None) == DocItemLabel.TEXT
    )
    assert prose_item.text == fragment
    assert "√" not in (prose_item.text or "")
    assert formula.text == fragment
    assert "√" not in (formula.text or "")
    status = get_formula_status(formula)
    assert status in {FORMULA_STATUS_VALID, FORMULA_STATUS_SUSPICIOUS}
    assert cell.text == fragment
    assert "√" not in cell.text
