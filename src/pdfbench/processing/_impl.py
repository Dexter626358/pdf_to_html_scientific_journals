"""Compatibility aggregator + paragraph helpers (P09/P10).

Thematic implementations live in ``pdfbench.processing.*``.
Paragraph merge helpers stay here until DeepSeek finishes P10.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from pdfbench.processing._common import (
    _is_literature_header,
    _item_page_no,
)
from pdfbench.processing.figures import (
    bold_figure_captions_in_markdown,
    is_figure_caption_text,
    number_images_in_text,
    prune_chart_overlay_texts,
    rename_exported_images,
    strip_images_keep_captions,
)
from pdfbench.processing.formulas import (
    EXPECTED_ENERGY_FUNCTIONAL_W,
    FORMULA_STATUS_FALLBACK_IMAGE,
    FORMULA_STATUS_META_KEY,
    FORMULA_STATUS_SUSPICIOUS,
    FORMULA_STATUS_VALID,
    classify_formula_text,
    compact_stoichiometry,
    format_chemical_subscripts,
    format_ion_charges,
    get_formula_status,
    heal_formula_artifacts,
    heal_latin_typography,
    heal_markdown_formulas,
    heal_scientific_indices,
    heal_scientific_notation,
    is_broken_formula_text,
    recover_broken_formulas,
    reconstruct_epr_constants_latex,
    set_formula_status,
    strip_formula_enrichment_garbage,
)
from pdfbench.processing.metadata import (
    extract_inline_artifacts,
    is_artifact_only_text,
    normalize_meta_line,
    promote_meta_identifiers,
    split_inline_artifacts,
    split_meta_identifier_lines,
    _INLINE_META_RE,
)
from pdfbench.processing.whitespace import (
    _ACCENT_SPACE_RE,
    _CAPTION_SPLIT_LETTER_RE,
    _FOOTNOTE_REF_RE,
    _GLUED_PREP_RE,
    _HYPHEN_BREAK_RE,
    _SOFT_HYPHEN_RE,
    _SOFT_HYPHENS,
    _STRONG_ENDERS,
    _URL_CONTINUE_RE,
    _URL_TAIL_RE,
    _load_pdf_char_boxes,
    _leading_word_char_boxes,
    geometry_suggests_prep_split,
    heal_url_spaces,
    join_false_spaces_lexical,
    join_initial_false_spaces,
    should_join_false_space,
    should_unglue_preposition,
    unglue_dropcaps_geometric,
    unglue_prepositions_lexical,
    unglue_trailing_prepositions,
)

# Lazy-friendly re-exports for legacy string cleanup helpers.
from pdfbench.processing.pipeline import clean_text_content, cleanup_document_texts  # noqa: E402

logger = logging.getLogger(__name__)



def _is_broken_url_join(left: str, right: str) -> bool:
    """True when Docling split a URL across two blocks (``https://www.`` + ``hoover...``)."""
    left = (left or "").rstrip()
    right = (right or "").lstrip()
    if not left or not right:
        return False
    if not _URL_TAIL_RE.search(left):
        return False
    if not _URL_CONTINUE_RE.match(right):
        return False
    # Не склеивать конец ссылки со следующей библиографической записью («…tech.Thiel P.»).
    if re.match(r"[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё\-']+\s+[A-ZА-ЯЁ]\.", right):
        return False
    # Продолжение должно выглядеть как хост/путь, а не обычное слово.
    if not (
        re.match(r"(?:www\.)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}", right)
        or re.match(r"[A-Za-z0-9._~\-]+/", right)
        or re.match(r"[A-Za-z0-9._~\-]{1,10}$", right.rstrip(".,);]"))
    ):
        return False
    # Обрыв посередине хоста/пути: хвост URL заканчивается на . / - _
    return bool(re.search(r"https?://\S*[./\-_]$", left, flags=re.IGNORECASE))




def _strip_false_list_prefix(right: str) -> str:
    """Убрать ложный номер «3. » у продолжения библиографической записи."""
    return re.sub(r"^\d{1,3}\.\s+", "", right.lstrip())




def _is_bibliography_continuation(left: str, right: str) -> bool:
    """Обрыв записи литературы: «…Центральной» + «Камчатской депрессии // …»."""
    left = left.rstrip()
    right_body = _strip_false_list_prefix(right)
    if not left or not right_body:
        return False
    if left.endswith(_STRONG_ENDERS):
        return False
    if "//" in left:
        return False
    has_author_initials = bool(
        re.search(r"[А-ЯA-Z]\.\s*[А-ЯA-Z]\.", left)
        or re.search(r"[A-Z]\.\s*[A-Z]\.", left)
    )
    if not has_author_initials:
        return False
    if "//" in right_body:
        return True
    # Продолжение с заглавной без точки в конце левой части.
    return right_body[0].isupper() and not right_body[0].isdigit()




def _paragraph_join(left: str, right: str) -> str:
    left = left.rstrip()
    right = right.lstrip()
    if _is_broken_url_join(left, right):
        return left + right
    if left.endswith(_SOFT_HYPHENS):
        return left[:-1] + right
    if _is_bibliography_continuation(left, right):
        return f"{left} {_strip_false_list_prefix(right)}"
    return f"{left} {right}"




def _is_sentence_continuation(text: str) -> bool:
    t = (text or "").lstrip()
    if not t:
        return False
    ch = t[0]
    return ch.islower() or ch.isdigit()




def _should_merge_paragraphs(left: str, right: str) -> bool:
    """True when Docling split one logical sentence across two text items."""
    left = left.rstrip()
    right = right.lstrip()
    if not left or not right:
        return False
    if is_artifact_only_text(left) or is_artifact_only_text(right):
        return False
    if _is_broken_url_join(left, right):
        return True
    if _is_bibliography_continuation(left, right):
        return True
    if left.endswith(_SOFT_HYPHENS):
        # "круп-" + "ного" / "об-" + "разцов"
        return right[0].isalnum()
    # "аффективную сторону:" + "оценку эмпатии…"
    if left.endswith(":"):
        return right[0].islower()
    if left.endswith(_STRONG_ENDERS):
        return False
    # Mid-sentence wrap: "... является" + "измельчение ..."
    first = right[0]
    return first.islower() or first.isdigit()




def merge_broken_paragraphs(doc: Any, *, changes: Any | None = None) -> int:
    """Merge adjacent body paragraphs split by PDF line wrapping.

    P07: каждая склейка пишется в changes.jsonl (rule_id=merge_paragraphs).
    """
    from docling_core.types.doc import DocItemLabel, TextItem

    merge_labels = {DocItemLabel.TEXT, DocItemLabel.LIST_ITEM}
    if hasattr(DocItemLabel, "PARAGRAPH"):
        merge_labels.add(DocItemLabel.PARAGRAPH)

    paras: list[Any] = []
    for item, _level in doc.iterate_items():
        if not (isinstance(item, TextItem) and item.label in merge_labels):
            continue
        # Пропускаем чистые мета/email/(источник) — склейка через них.
        if is_artifact_only_text(item.text or item.orig or ""):
            continue
        paras.append(item)

    if len(paras) < 2:
        return 0

    to_delete: list[Any] = []
    i = 0
    merges = 0
    while i < len(paras) - 1:
        cur = paras[i]
        left = (cur.text or cur.orig or "").strip()
        # Пустые абзацы между «го-» и «сударственного» мешают склейке.
        j = i + 1
        while j < len(paras) and not (paras[j].text or paras[j].orig or "").strip():
            to_delete.append(paras[j])
            paras.pop(j)
        if j >= len(paras):
            break
        nxt = paras[j]
        right = (nxt.text or nxt.orig or "").strip()
        if not _should_merge_paragraphs(left, right):
            i += 1
            continue
        joined = _paragraph_join(left, right)
        cur.text = joined
        if hasattr(cur, "orig"):
            cur.orig = joined
        to_delete.append(nxt)
        paras.pop(j)
        merges += 1
        if changes is not None:
            changes.record(
                stage="postprocess",
                rule_id="merge_paragraphs",
                decision="applied",
                old=f"{left}\n{right}",
                new=joined,
                block_id=str(getattr(cur, "self_ref", "") or ""),
                page_no=_item_page_no(cur),
            )
        # Keep `i` to allow chaining further fragments into the same paragraph.

    # Unique delete list (empty skips may overlap conceptually but objects differ)
    uniq: list[Any] = []
    seen: set[int] = set()
    for item in to_delete:
        key = id(item)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(item)

    if uniq:
        doc.delete_items(node_items=uniq)
        logger.info("Склеил разорванные абзацы: %d мест", merges)
    return merges




def move_footnotes_to_end(doc: Any, *, changes: Any | None = None) -> int:
    """Move FOOTNOTE items to the end of the main text (before literature if any)."""
    from docling_core.types.doc import DocItemLabel, TextItem

    footnotes: list[Any] = []
    lit_header: Any | None = None
    order = [(item, level) for item, level in doc.iterate_items()]
    index_before = {id(item): i for i, (item, _level) in enumerate(order)}
    prev_ref_before = {
        id(item): (str(getattr(order[i - 1][0], "self_ref", "") or "") if i else "")
        for i, (item, _level) in enumerate(order)
    }
    for item, _level in order:
        if not isinstance(item, TextItem):
            continue
        if item.label == DocItemLabel.FOOTNOTE:
            footnotes.append(item)
        elif (
            lit_header is None
            and item.label == DocItemLabel.SECTION_HEADER
            and _is_literature_header(item.text or "")
        ):
            lit_header = item

    if not footnotes:
        return 0

    payload: list[tuple[str, str | None, str, int | None, int, str]] = []
    for item in footnotes:
        text = (item.text or item.orig or "").strip()
        if not text:
            continue
        orig = item.orig if isinstance(getattr(item, "orig", None), str) else text
        payload.append(
            (
                text,
                orig,
                str(getattr(item, "self_ref", "") or ""),
                _item_page_no(item),
                index_before.get(id(item), -1),
                prev_ref_before.get(id(item), ""),
            )
        )

    doc.delete_items(node_items=footnotes)

    if not payload:
        return 0

    if lit_header is not None:
        # Insert in order immediately before literature.
        cursor = lit_header
        for text, orig, *_rest in reversed(payload):
            cursor = doc.insert_text(
                sibling=cursor,
                label=DocItemLabel.FOOTNOTE,
                text=text,
                orig=orig,
                after=False,
            )
    else:
        for text, orig, *_rest in payload:
            doc.add_text(label=DocItemLabel.FOOTNOTE, text=text, orig=orig)

    if changes is not None:
        destination = (
            "before_literature" if lit_header is not None else "end_of_body"
        )
        after_items = [item for item, _level in doc.iterate_items()]
        index_after = {id(item): i for i, item in enumerate(after_items)}
        inserted = [
            item
            for item in after_items
            if isinstance(item, TextItem) and item.label == DocItemLabel.FOOTNOTE
        ]
        for (text, _orig, ref, page, before_i, before_prev), node in zip(
            payload, inserted
        ):
            i = index_after.get(id(node), -1)
            prev_ref = (
                str(getattr(after_items[i - 1], "self_ref", "") or "") if i > 0 else ""
            )
            next_ref = (
                str(getattr(after_items[i + 1], "self_ref", "") or "")
                if 0 <= i < len(after_items) - 1
                else ""
            )
            changes.record(
                stage="postprocess",
                rule_id="move_footnotes_to_end",
                decision="moved",
                old=text,
                new=text,
                block_id=ref,
                page_no=page,
                evidence=(
                    f"before: index={before_i}, prev={before_prev}; "
                    f"after: index={i}, prev={prev_ref}, next={next_ref}; "
                    f"destination={destination}"
                ),
            )

    logger.info("Перенёс сноски в конец текста: %d", len(payload))
    return len(payload)

