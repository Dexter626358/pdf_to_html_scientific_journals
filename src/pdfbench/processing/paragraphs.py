"""Paragraph merge and footnote relocation (P09).

P10: склейка учитывает страницу, колонку и структурные препятствия,
а provenance обеих частей сохраняется и указывает на свои фрагменты.
"""

from __future__ import annotations

from typing import Any

from pdfbench.processing._common import _is_literature_header, _item_page_no
from pdfbench.processing._impl import (
    _paragraph_join,
    _should_merge_paragraphs,
    move_footnotes_to_end,
)
from pdfbench.processing.metadata import is_artifact_only_text

__all__ = [
    "_is_literature_header",
    "_paragraph_join",
    "_should_merge_paragraphs",
    "merge_broken_paragraphs",
    "move_footnotes_to_end",
]

_STRUCTURAL_LABELS = {
    "section_header",
    "title",
    "formula",
    "table",
    "picture",
    "caption",
}


def _item_label(item: Any) -> str:
    label = getattr(item, "label", None)
    return str(getattr(label, "value", label) or "").lower()


def _merge_blocked_by_structure(doc: Any, cur: Any, nxt: Any) -> bool:
    """P10: между абзацами стоит структурный элемент — склейка запрещена.

    Проверка идёт по порядку документа и работает даже без координат.
    """
    order = [item for item, _level in doc.iterate_items()]
    positions = {id(item): i for i, item in enumerate(order)}
    i, j = positions.get(id(cur)), positions.get(id(nxt))
    if i is None or j is None or j <= i + 1:
        return False
    return any(_item_label(item) in _STRUCTURAL_LABELS for item in order[i + 1 : j])


def _normalized_box(bbox: Any) -> tuple[float, float, float, float] | None:
    """Вернуть (left, top, right, bottom) в системе top-left.

    Docling хранит bbox либо с BOTTOMLEFT (t — верхняя, b — нижняя),
    либо с TOPLEFT (t — верхняя, b — нижняя). Для зазоров и высоты
    приводим обе системы к одному виду.
    """
    try:
        left, right = float(bbox.l), float(bbox.r)
        top, bottom = float(bbox.t), float(bbox.b)
    except (TypeError, ValueError, AttributeError):
        return None
    origin_raw = getattr(bbox, "coord_origin", "BOTTOMLEFT")
    origin = str(getattr(origin_raw, "value", origin_raw)).upper()
    if origin.startswith("BOTTOM"):
        top, bottom = -top, -bottom
    if bottom < top:
        top, bottom = bottom, top
    return left, top, right, bottom


def _merge_geometry_blocked(cur: Any, nxt: Any) -> bool:
    """P10: разные страницы/колонки или слишком большой вертикальный зазор."""
    cur_prov = getattr(cur, "prov", None) or []
    nxt_prov = getattr(nxt, "prov", None) or []
    if not cur_prov or not nxt_prov:
        return False
    pc, pn = cur_prov[0], nxt_prov[0]
    if int(getattr(pc, "page_no", 0) or 0) != int(getattr(pn, "page_no", 0) or 0):
        return True

    cur_boxes = [b for b in (_normalized_box(getattr(p, "bbox", None)) for p in cur_prov) if b]
    nxt_boxes = [b for b in (_normalized_box(getattr(p, "bbox", None)) for p in nxt_prov) if b]
    if not cur_boxes or not nxt_boxes:
        return False
    # Конец уже склеенного блока — самый нижний фрагмент, начало следующего —
    # самый верхний.
    cur_last = max(cur_boxes, key=lambda box: box[3])
    nxt_first = min(nxt_boxes, key=lambda box: box[1])
    left_c, top_c, _right_c, bottom_c = cur_last
    left_n, top_n, _right_n, _bottom_n = nxt_first
    if abs(left_c - left_n) > 24.0:  # другая колонка
        return True
    height = min(bottom_c - top_c, _bottom_n - top_n)
    if height <= 0:
        return False
    gap = top_n - bottom_c
    return gap > 1.2 * height


def _set_charspan(prov: Any, span: tuple[int, int]) -> None:
    if not hasattr(prov, "charspan"):
        return
    try:
        prov.charspan = span
    except (TypeError, ValueError):
        return


def _merge_provenance(cur: Any, nxt: Any, joined: str, right: str, left: str) -> None:
    """P10: обе записи prov указывают на свои фрагменты объединённого текста.

    Границы уже склеенных фрагментов не перезаписываются: при цепочке
    «об-» + «разцов» + «материала.» каждый prov сохраняет свой участок.
    """
    cur_prov = list(getattr(cur, "prov", None) or [])
    nxt_prov = list(getattr(nxt, "prov", None) or [])
    if not cur_prov and not nxt_prov:
        return
    if joined.endswith(right):
        split = len(joined) - len(right)
    else:
        split = len(left)
    split = max(0, min(split, len(joined)))
    if len(cur_prov) == 1:
        # Свежий блок: весь его текст — первый фрагмент объединённого.
        _set_charspan(cur_prov[0], (0, split))
    # Иначе это уже склеенный блок: не трогаем размеченные ранее границы.
    for prov in nxt_prov:
        _set_charspan(prov, (split, len(joined)))
    merged = cur_prov + nxt_prov
    try:
        cur.prov = merged
    except (TypeError, ValueError):
        return


def merge_broken_paragraphs(doc: Any, *, changes: Any | None = None) -> int:
    """Merge adjacent body paragraphs split by PDF line wrapping (P10)."""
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
        # P10: не склеивать через структурный элемент и через границу
        # страницы/колонки или слишком большой вертикальный зазор.
        if _merge_blocked_by_structure(doc, cur, nxt) or _merge_geometry_blocked(
            cur, nxt
        ):
            i += 1
            continue
        joined = _paragraph_join(left, right)
        cur.text = joined
        if hasattr(cur, "orig"):
            cur.orig = joined
        _merge_provenance(cur, nxt, joined, right, left)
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

    return merges
