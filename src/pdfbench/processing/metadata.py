"""Article metadata and inline artifact extraction (P09)."""

from __future__ import annotations

import logging
import re
from typing import Any

from pdfbench.processing._common import _item_page_no

logger = logging.getLogger(__name__)


def _is_sentence_continuation(text: str) -> bool:
    """True if ``text`` looks like a continuation of the previous sentence."""
    t = (text or "").lstrip()
    if not t:
        return False
    ch = t[0]
    return ch.islower() or ch.isdigit()


# Только склейка метаданных *внутрь* слова: «гоИндекс УДК … сударственного».
# Самостоятельные УДК/DOI/ГРНТИ (в т.ч. «УДК 115.4:101.1») не трогаем.
# Между полями пробел опционален: в PDF часто «236Код …11DOI:».
_INLINE_META_RE = re.compile(
    r"(?P<pre>[А-Яа-яЁёA-Za-z]{1,5})"
    r"(?:Индекс\s+)?УДК\s+[\d.:\-—–/]+"
    r"(?:\s*Код\s+ГРНТИ\s+[\d.\-—–]+)?"
    r"(?:\s*DOI:\s*\S+)?"
    r"\s*(?P<post>[А-Яа-яЁёA-Za-z]+)",
    flags=re.IGNORECASE,
)


# Чужеродные вставки, врезанные в абзац извлечением (email / УДК / источник).
_EMAIL_ARTIFACT_RE = re.compile(
    r"(?:E-?mail|Email|Эл\.?\s*почта)\s*:\s*[\w.+-]+@[\w.-]+\.\w+",
    flags=re.IGNORECASE,
)


_SOURCE_ARTIFACT_RE = re.compile(
    r"\(\s*источник\s*:[^)]+\)",
    flags=re.IGNORECASE,
)


_META_ARTIFACT_RE = re.compile(
    r"(?:"
    r"(?::\d{1,4}(?:\.\d+)?\s+)|"
    r"(?:Индекс\s+)?УДК\s+[\d.:\-—–/]+\s*|"
    r"Код\s+ГРНТИ\s+[\d.\-—–]+\s*|"
    r"DOI:\s*\S+\s*|"
    r"EDN:\s*\S+\s*"
    r")+",
    flags=re.IGNORECASE,
)


# Полная мета-строка (для выноса перед текстом статьи).
_META_LINE_RE = re.compile(
    r"(?:Индекс\s+)?УДК\s+[\d.:\-—–/]+"
    r"(?:\s*Код\s+ГРНТИ\s+[\d.\-—–]+)?"
    r"(?:\s*DOI:\s*\S+)?"
    r"(?:\s*EDN:\s*\S+)?",
    flags=re.IGNORECASE,
)


_GLUED_WORD_META_RE = re.compile(
    r"(?P<pre>[А-Яа-яЁёA-Za-z]{1,8})"
    r"(?P<meta>(?:Индекс\s+)?УДК\s+[\d.:\-—–/]+"
    r"(?:\s*Код\s+ГРНТИ\s+[\d.\-—–]+)?"
    r"(?:\s*DOI:\s*\S+)?"
    r"(?:\s*EDN:\s*\S+)?)\s*"
    r"(?P<post>[А-Яа-яЁёA-Za-z]+)",
    flags=re.IGNORECASE,
)


_UDK_PART_RE = re.compile(r"(?:Индекс\s+)?УДК\s+[\d.:\-—–/]+", flags=re.IGNORECASE)


_GRNTI_PART_RE = re.compile(r"Код\s+ГРНТИ\s+[\d.\-—–]+", flags=re.IGNORECASE)


_DOI_PART_RE = re.compile(r"DOI:\s*\S+", flags=re.IGNORECASE)

_EDN_PART_RE = re.compile(r"EDN:\s*\S+", flags=re.IGNORECASE)

_DATE_PART_RE = re.compile(
    r"(?:Поступила\s+в\s+редакцию|Принята\s+к\s+публикации|После\s+доработки)"
    r"\s+\d{1,2}\.\d{1,2}\.\d{4}\s*г?\.?",
    flags=re.IGNORECASE,
)



def is_artifact_only_text(text: str) -> bool:
    """True when the whole block is email / meta / (источник:…) intrusion."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return False
    if _EMAIL_ARTIFACT_RE.fullmatch(t):
        return True
    if _SOURCE_ARTIFACT_RE.fullmatch(t):
        return True
    # Meta run may leave trailing punctuation noise.
    compact = t.strip(" ;,.")
    if _META_ARTIFACT_RE.fullmatch(compact) or _META_ARTIFACT_RE.fullmatch(compact + " "):
        return True
    if re.fullmatch(
        r"(?::\d{1,4}(?:\.\d+)?\s+)?(?:Код\s+ГРНТИ\s+[\d.\-—–]+\s*)?(?:DOI:\s*\S+\s*)+",
        t + " ",
        flags=re.IGNORECASE,
    ):
        return True
    return bool(
        re.fullmatch(
            r":?\d{1,4}(?:\.\d+)?\s+Код\s+ГРНТИ\s+[\d.\-—–]+(?:\s+DOI:\s*\S+)?",
            t,
            flags=re.IGNORECASE,
        )
    )



def split_meta_identifier_lines(raw: str) -> list[str]:
    """Разобрать УДК/ГРНТИ/DOI в столбик, как в PDF (по одной строке на поле)."""
    s = (raw or "").strip().strip(" ;,")
    if not s:
        return []
    # Склейки без пробела: «236Код», «11.01.11DOI:»
    s = re.sub(r"([\d./:\-—–])(?=Код\s+ГРНТИ)", r"\1 ", s, flags=re.IGNORECASE)
    s = re.sub(r"([\d./:\-—–])(?=DOI:)", r"\1 ", s, flags=re.IGNORECASE)
    s = re.sub(r"(ГРНТИ\s+[\d.\-—–]+)(?=DOI:)", r"\1 ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()

    lines: list[str] = []
    udk = _UDK_PART_RE.search(s)
    if udk:
        part = udk.group(0).strip()
        if not re.match(r"(?i)индекс\s+удк\b", part):
            part = f"Индекс {part}"
        lines.append(part)
    grnti = _GRNTI_PART_RE.search(s)
    if grnti:
        lines.append(grnti.group(0).strip())
    doi = _DOI_PART_RE.search(s)
    if doi:
        lines.append(doi.group(0).strip().rstrip(".,;"))
    edn = _EDN_PART_RE.search(s)
    if edn:
        lines.append(edn.group(0).strip().rstrip(".,;"))
    for date_match in _DATE_PART_RE.finditer(s):
        lines.append(re.sub(r"\s+", " ", date_match.group(0)).strip())
    if lines:
        return lines
    # Обломок без явных частей — одной строкой.
    return [s] if s else []



def normalize_meta_line(raw: str) -> str:
    """Сжать идентификаторы в одну строку (для логов / сравнения)."""
    lines = split_meta_identifier_lines(raw)
    return " ".join(lines)



def split_inline_artifacts(text: str) -> tuple[str, list[str]]:
    """Peel email / (источник:…) glued into a sentence.

    УДК/ГРНТИ/DOI выносятся отдельно в ``promote_meta_identifiers``.
    Returns ``(body, artifacts)``. Pure artifact blocks are left unchanged
    (empty artifact list) so they stay as separate items.
    """
    raw = text or ""
    if not raw.strip():
        return raw, []
    if is_artifact_only_text(raw):
        return raw.strip(), []

    artifacts: list[str] = []
    remaining = raw
    patterns = (_EMAIL_ARTIFACT_RE, _SOURCE_ARTIFACT_RE)

    guard = 0
    while guard < 8:
        guard += 1
        found: re.Match[str] | None = None
        for pattern in patterns:
            for match in pattern.finditer(remaining):
                after = remaining[match.end() :]
                if not _is_sentence_continuation(after):
                    continue
                # Leading or mid-paragraph intrusion before a continuation.
                found = match
                break
            if found is not None:
                break
        if found is None:
            break
        artifact = found.group(0).strip()
        if artifact:
            artifacts.append(artifact)
        before = remaining[: found.start()].rstrip()
        after = remaining[found.end() :].lstrip()
        if before and after:
            remaining = f"{before} {after}"
        else:
            remaining = before or after

    body = re.sub(r"[ \t]{2,}", " ", remaining).strip()
    return body, artifacts



def _find_article_body_anchor(doc: Any) -> Any | None:
    """Первый абзац статьи (не ключевые слова / не мета) — якорь «перед текстом»."""
    from docling_core.types.doc import DocItemLabel, TextItem

    body_labels = {DocItemLabel.TEXT, DocItemLabel.LIST_ITEM}
    if hasattr(DocItemLabel, "PARAGRAPH"):
        body_labels.add(DocItemLabel.PARAGRAPH)

    for item, _level in doc.iterate_items():
        if not isinstance(item, TextItem) or item.label not in body_labels:
            continue
        text = (item.text or "").strip()
        if len(text) < 60:
            continue
        low = text.lower()
        if low.startswith(("ключевые слова", "keywords")):
            continue
        if is_artifact_only_text(text):
            continue
        if _META_LINE_RE.fullmatch(text):
            continue
        if split_meta_identifier_lines(text) and len(text) < 160 and not re.search(
            r"[.!?…]\s", text
        ):
            # Короткий столбик мета без предложения статьи.
            continue
        return item
    return None



def _meta_line_rank(line: str) -> int:
    low = line.lower()
    if "удк" in low:
        return 0
    if "грнти" in low:
        return 1
    if "doi" in low:
        return 2
    return 3



def _pdf_words_in_bbox(pdf_path: Any, item: Any) -> str:
    """P11: слова PDF внутри prov.bbox (для координатного подтверждения)."""
    from pathlib import Path

    import pymupdf

    prov = getattr(item, "prov", None) or []
    if not prov or not pdf_path:
        return ""
    path = Path(str(pdf_path))
    if not path.is_file():
        return ""
    page_no = int(getattr(prov[0], "page_no", 0) or 0)
    bbox = getattr(prov[0], "bbox", None)
    if page_no < 1 or bbox is None:
        return ""
    try:
        with pymupdf.open(path) as pdf:
            if page_no > pdf.page_count:
                return ""
            page = pdf[page_no - 1]
            origin_raw = getattr(bbox, "coord_origin", "BOTTOMLEFT")
            origin = str(getattr(origin_raw, "value", origin_raw)).upper()
            left, right = float(bbox.l), float(bbox.r)
            top, bottom = float(bbox.t), float(bbox.b)
            if origin.startswith("BOTTOM"):
                height = float(page.rect.height)
                top, bottom = height - top, height - bottom
            rect = pymupdf.Rect(left, min(top, bottom), right, max(top, bottom))
            words = page.get_text("words", clip=rect) or []
    except Exception:  # noqa: BLE001 — битый PDF: подтверждения нет, текст не меняем
        return ""
    return " ".join(str(word[4]) for word in words).lower()


def _glued_meta_confirmed(pdf_path: Any, item: Any, meta: str) -> bool:
    """P11: подтверждены ли метаданные словами PDF в области блока."""
    words = _pdf_words_in_bbox(pdf_path, item)
    if not words:
        return False
    low = meta.lower()
    markers = [marker for marker in ("удк", "грнти", "doi", "edn") if marker in low]
    return bool(markers) and all(marker in words for marker in markers)


def promote_meta_identifiers(
    doc: Any, *, changes: Any | None = None, pdf_path: Any | None = None
) -> int:
    """Вынести УДК/ГРНТИ/DOI/EDN из середины текста столбиком перед статьёй.

    Пример: ``…состоИндекс УДК … DOI: … янию…`` → слово ``состоянию`` в абзаце,
    а перед текстом — три блока::

        Индекс УДК …
        Код ГРНТИ …
        DOI: …

    P11: вырезание метаданных, вклеенных внутрь слова, выполняется только
    при координатном подтверждении словами PDF (``prov.bbox``); иначе
    исходный текст не меняется.
    """
    from docling_core.types.doc import DocItemLabel, TextItem

    collected: list[str] = []
    to_delete: list[Any] = []

    for item in list(getattr(doc, "texts", []) or []):
        if not isinstance(item, TextItem):
            continue
        raw = item.text or ""
        if not raw.strip():
            continue

        # 1) Склейка внутрь слова: состоИндекс УДК … янию
        glued_matches = list(_GLUED_WORD_META_RE.finditer(raw))
        if glued_matches and not all(
            _glued_meta_confirmed(pdf_path, item, match.group("meta"))
            for match in glued_matches
        ):
            # Нет координатного подтверждения — не трогаем ни слово, ни метаданные.
            continue

        def _glued_repl(match: re.Match[str]) -> str:
            meta = match.group("meta").strip()
            if meta:
                collected.append(meta)
            return f"{match.group('pre')}{match.group('post')}"

        updated = _GLUED_WORD_META_RE.sub(_glued_repl, raw)

        # 2) Цельная мета-строка внутри абзаца (не на всё содержимое)
        def _line_repl(match: re.Match[str]) -> str:
            meta = match.group(0).strip()
            if meta:
                collected.append(meta)
            return " "

        if not _META_LINE_RE.fullmatch(updated.strip()):
            updated = _META_LINE_RE.sub(_line_repl, updated)

        updated = re.sub(r"[ \t]{2,}", " ", updated).strip()

        # 3) Блок целиком — только мета / обломок «:101.1 Код ГРНТИ…»
        if is_artifact_only_text(raw) or (
            updated and _META_LINE_RE.fullmatch(updated)
        ) or (is_artifact_only_text(updated) if updated else False):
            blob = raw if is_artifact_only_text(raw) else updated
            low = blob.lower()
            if "удк" in low or "грнти" in low or "doi:" in low:
                collected.append(blob)
                to_delete.append(item)
                continue

        if updated != raw:
            item.text = updated
            if hasattr(item, "orig"):
                item.orig = updated
            if changes is not None:
                changes.record(
                    stage="postprocess",
                    rule_id="promote_meta_identifiers",
                    decision="applied",
                    old=raw,
                    new=updated,
                    block_id=str(getattr(item, "self_ref", "") or ""),
                    page_no=_item_page_no(item),
                )

    # Столбик: УДК / ГРНТИ / DOI — по строке, без дублей.
    lines: list[str] = []
    seen: set[str] = set()
    for blob in collected:
        for line in split_meta_identifier_lines(blob):
            key = re.sub(r"\s+", " ", line).strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            lines.append(line)
    lines.sort(key=_meta_line_rank)

    if to_delete:
        if changes is not None:
            for node in to_delete:
                changes.record(
                    stage="postprocess",
                    rule_id="promote_meta_identifiers",
                    decision="deleted",
                    old=str(getattr(node, "text", None) or ""),
                    block_id=str(getattr(node, "self_ref", "") or ""),
                    page_no=_item_page_no(node),
                )
        doc.delete_items(node_items=to_delete)

    if not lines:
        return 0

    anchor = _find_article_body_anchor(doc)
    inserted = 0
    if anchor is not None:
        cursor = anchor
        for line in reversed(lines):
            cursor = doc.insert_text(
                sibling=cursor,
                label=DocItemLabel.TEXT,
                text=line,
                orig=line,
                after=False,
            )
            inserted += 1
            if changes is not None:
                changes.record(
                    stage="postprocess",
                    rule_id="promote_meta_identifiers",
                    decision="added",
                    new=line,
                    block_id=str(getattr(cursor, "self_ref", "") or ""),
                    page_no=_item_page_no(cursor),
                )
    else:
        for line in lines:
            created = doc.add_text(label=DocItemLabel.TEXT, text=line, orig=line)
            inserted += 1
            if changes is not None:
                changes.record(
                    stage="postprocess",
                    rule_id="promote_meta_identifiers",
                    decision="added",
                    new=line,
                    block_id=str(getattr(created, "self_ref", "") or ""),
                    page_no=_item_page_no(created),
                )

    logger.info("Вынес мета-идентификаторы столбиком перед текстом: %d", inserted)
    return inserted



def extract_inline_artifacts(doc: Any, *, changes: Any | None = None) -> int:
    """Вынести email / (источник:…) из середины абзацев.

    Артефакты вставляются рядом как CAPTION, чтобы не мешать склейке
    разорванных предложений в ``merge_broken_paragraphs``.
    УДК/ГРНТИ/DOI — см. ``promote_meta_identifiers``.
    """
    from docling_core.types.doc import DocItemLabel, TextItem

    body_labels = {DocItemLabel.TEXT}
    if hasattr(DocItemLabel, "PARAGRAPH"):
        body_labels.add(DocItemLabel.PARAGRAPH)

    # Снимок списка: insert_text меняет дерево.
    targets = [
        item
        for item, _level in doc.iterate_items()
        if isinstance(item, TextItem) and item.label in body_labels
    ]

    peeled = 0
    for item in targets:
        raw = item.text or ""
        body, artifacts = split_inline_artifacts(raw)
        if not artifacts:
            continue
        item.text = body
        if hasattr(item, "orig"):
            item.orig = body
        if changes is not None:
            changes.record(
                stage="postprocess",
                rule_id="extract_inline_artifacts",
                decision="applied",
                old=raw,
                new=body,
                block_id=str(getattr(item, "self_ref", "") or ""),
                page_no=_item_page_no(item),
                evidence="вынесена вставка из абзаца",
            )
        # Вставляем после текущего body — в reading order артефакт рядом,
        # но CAPTION не входит в merge-кандидаты.
        cursor = item
        for artifact in artifacts:
            cursor = doc.insert_text(
                sibling=cursor,
                label=DocItemLabel.CAPTION,
                text=artifact,
                orig=artifact,
                after=True,
            )
            peeled += 1
            if changes is not None:
                changes.record(
                    stage="postprocess",
                    rule_id="extract_inline_artifacts",
                    decision="added",
                    new=artifact,
                    block_id=str(getattr(cursor, "self_ref", "") or ""),
                    page_no=_item_page_no(cursor),
                    evidence=f"source={getattr(item, 'self_ref', '')}",
                )
    if peeled:
        logger.info("Вынес вставки из абзацев: %d фрагментов", peeled)
    return peeled


__all__ = [
    "_INLINE_META_RE",
    "extract_inline_artifacts",
    "is_artifact_only_text",
    "normalize_meta_line",
    "promote_meta_identifiers",
    "split_inline_artifacts",
    "split_meta_identifier_lines",
]
