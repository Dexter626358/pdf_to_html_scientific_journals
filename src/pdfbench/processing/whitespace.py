"""Whitespace / preposition / dropcap unglue (P09)."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from pdfbench.processing._common import _item_bbox_topleft, _item_page_no

logger = logging.getLogger(__name__)



_SOFT_HYPHENS = ("-", "\u00ad", "\u2010", "\u2011")


_STRONG_ENDERS = tuple(".!?;…")  # colon intentionally excluded (see merge rules)


# Узкий ремонт ложной склейки «. Вэтих» (не трогаем нормальные слова вроде «Современная»).
_GLUED_PREP_RE = re.compile(
    r"(?<=[.!?…]\s)([Вв])(этих|этом|этой|эту|этот|тех|тем|той|том)\b",
    flags=re.IGNORECASE,
)


# В подписях «Ил. 1. И змерения» → «Ил. 1. Измерения»
_CAPTION_SPLIT_LETTER_RE = re.compile(
    r"(?i)((?:ил|рис|fig(?:ure)?)\.?\s*\d+[a-zа-я]?\.?\s+)([А-ЯЁA-Z])\s+([а-яёa-z]{2,})"
)


_HYPHEN_BREAK_RE = re.compile(
    r"(?<=[А-Яа-яЁёA-Za-z])(?:\u00ad|\u2010|\u2011|-)\s+(?=[а-яёa-z])"
)


_SOFT_HYPHEN_RE = re.compile(r"\u00ad\s*")


_ACCENT_SPACE_RE = re.compile(r"(\w)\u0301\s+(\w)")


# Ссылочный номер сноски в тексте: «политики 1 .» → «политики [1].»
_FOOTNOTE_REF_RE = re.compile(r"(?<=\S)\s+(\d{1,2}|\*)\s+\.")


# Склеенный предлог + слово: общее правило, без белого списка форм.
_GLUED_PREP_TOKEN_RE = re.compile(
    r"(?<![А-Яа-яЁёA-Za-z])([ВвКкСсОоУу])([а-яё]{5,})\b"
)


_LEADING_GLUED_PREP_RE = re.compile(r"^([ВвКкСсОоУу])([а-яё]{4,})")


_PREP_LETTERS = set("ВвКкСсОоУу")


_MORPH = None



def _morph():
    """Lazy pymorphy3 analyzer (heavy import / dict load)."""
    global _MORPH
    if _MORPH is None:
        from pymorphy3 import MorphAnalyzer

        _MORPH = MorphAnalyzer()
    return _MORPH



def _is_known_word(word: str) -> bool:
    w = (word or "").lower()
    if len(w) < 2:
        return False
    return any(p.is_known for p in _morph().parse(w))



def should_unglue_preposition(
    prep: str,
    rest: str,
    *,
    at_phrase_start: bool = False,
) -> bool:
    """Общее решение: резать, если склейка не слово, а хвост — слово (или буквица).

    Не использует белый список конкретных форм вроде «Встатье»/«Крусской».
    """
    if prep not in _PREP_LETTERS or len(rest) < 5 or not rest.islower():
        return False
    glued = f"{prep}{rest}".lower()
    rest_l = rest.lower()
    glued_known = _is_known_word(glued)
    rest_known = _is_known_word(rest_l)
    # «вместо», «вместе», «красной», «современная» — целые слова словаря.
    if glued_known:
        return False
    if rest_known:
        return True
    # Академические/редкие хвосты вне словаря: только явный старт фразы/блока
    # с заглавным предлогом (типичная буквица / заголовок).
    if at_phrase_start and prep.isupper() and len(rest) >= 6:
        return True
    return False



def unglue_prepositions_lexical(text: str) -> str:
    """Разрезать склеенные предлоги В/К/С/О/У по морфологии (без whitelist форм)."""
    if not text:
        return text

    def _repl(match: re.Match[str]) -> str:
        prep, rest = match.group(1), match.group(2)
        before = text[: match.start()]
        after = text[match.end() :]
        # Фамилия + инициалы / аффилиация: «Кожурин А. И.», «Воротынов c».
        if re.match(r"\s+[А-ЯA-Z]\.\s*[А-ЯA-Z]\.", after):
            return match.group(0)
        if re.match(r"\s+[a-z]\b", after):
            return match.group(0)
        at_phrase_start = (not before.strip()) or bool(
            re.search(r"[.!?…»\"]\s*$", before)
        )
        if should_unglue_preposition(
            prep, rest, at_phrase_start=at_phrase_start
        ):
            return f"{prep} {rest}"
        return match.group(0)

    return _GLUED_PREP_TOKEN_RE.sub(_repl, text)



def _is_short_participle(word: str) -> bool:
    return any(
        p.is_known and ("PRTS" in p.tag or "PRTF" in p.tag)
        for p in _morph().parse((word or "").lower())
    )



def _is_noun_word(word: str) -> bool:
    return any(
        p.is_known and "NOUN" in p.tag for p in _morph().parse((word or "").lower())
    )



_TRAILING_PREP_GLUE_RE = re.compile(
    r"(?i)\b(?P<head>[а-яё]{4,})(?P<prep>на|по|из|от|для|при)\s+(?P<next>[а-яё]{4,})"
)



def unglue_trailing_prepositions(text: str) -> str:
    """«работна теплоэнергетические» → «работ на теплоэнергетические»."""
    if not text:
        return text

    def _repl(match: re.Match[str]) -> str:
        head = match.group("head")
        prep = match.group("prep")
        nxt = match.group("next")
        glued = f"{head}{prep}"
        # «основана», «аргона» — целые словоформы, не «основа/арго + на».
        if _is_short_participle(glued) or _is_noun_word(glued):
            return match.group(0)
        # «работна тепло…»: работ (NOUN) + на, а «работна» — краткое прил., не существительное.
        if _is_noun_word(head) and _is_known_word(nxt):
            return f"{head} {prep} {nxt}"
        return match.group(0)

    return _TRAILING_PREP_GLUE_RE.sub(_repl, text)



# «К ожурин А. И.» / «О зорнина С. П.» / «В оротынов c» / «Д олиновская-1»
_INITIAL_FALSE_SPACE_RE = re.compile(
    r"(?<![А-Яа-яЁёA-Za-z])([А-ЯЁ]) ([а-яё]{3,})"
    r"(?=(?:\s+(?:[А-ЯЁA-Z]\.|[А-ЯЁ]\s|[a-z]\b|,|//)|-\d))"
)



def join_initial_false_spaces(text: str) -> str:
    """Склеить ложный пробел после одиночной заглавной (фамилия в литературе)."""
    if not text:
        return text
    return _INITIAL_FALSE_SPACE_RE.sub(r"\1\2", text)



_SHORT_FUNCTION_WORDS = {
    "на",
    "по",
    "из",
    "от",
    "для",
    "при",
    "под",
    "над",
    "без",
    "не",
    "ни",
    "же",
    "ли",
    "бы",
    "то",
    "ко",
    "во",
    "со",
    "об",
    "обо",
    "к",
    "с",
    "о",
    "у",
    "в",
}



def _is_gent_plur_noun(word: str) -> bool:
    return any(
        p.is_known and "NOUN" in p.tag and "gent" in p.tag and "plur" in p.tag
        for p in _morph().parse((word or "").lower())
    )



def _is_short_adjective(word: str) -> bool:
    return any(
        p.is_known and "ADJS" in p.tag for p in _morph().parse((word or "").lower())
    )



def should_join_false_space(
    left: str, right: str, *, next_word: str = ""
) -> bool:
    """Склеить ``буду щее`` → ``будущее``, если склейка словарная, а не два слова."""
    if not left or not right or len(right) > 6:
        return False
    # Не трогаем пробелы вокруг тире/чисел.
    if re.search(r"[\d\-–—]", left) or re.search(r"[\d\-–—]", right):
        return False
    glued = f"{left}{right}"
    right_l = right.lower()
    # «перпендикуляр на» → «перпендикулярна»; но не «работ на тепло…» → «работна».
    if right_l == "на":
        if not _is_short_adjective(glued):
            return False
        if next_word and _is_gent_plur_noun(left):
            return False
        return True
    # Прочие короткие служебные — не склеивать.
    if right_l in _SHORT_FUNCTION_WORDS:
        return False
    if not _is_known_word(glued):
        return False
    left_known = _is_known_word(left)
    right_known = _is_known_word(right)
    # Два известных слова подряд («при этом», «как это») — не трогать.
    if left_known and right_known and len(right) >= 4:
        return False
    return True



def join_false_spaces_lexical(text: str) -> str:
    """Убрать ложные пробелы внутри слова по морфологии."""
    if not text:
        return text
    # split с захватом слов, чтобы не съедать пару «буду щее» соседним «как буду».
    pieces = re.split(r"([А-Яа-яЁё]+)", text)
    out: list[str] = []
    i = 0
    passes_guard = 0
    while i < len(pieces) and passes_guard < len(pieces) + 3:
        passes_guard += 1
        left = pieces[i]
        next_word = ""
        if (
            i + 4 < len(pieces)
            and pieces[i + 3] == " "
            and re.fullmatch(r"[А-Яа-яЁё]+", pieces[i + 4] or "")
        ):
            next_word = pieces[i + 4]
        if (
            i + 2 < len(pieces)
            and left
            and re.fullmatch(r"[А-Яа-яЁё]{2,24}", left)
            and pieces[i + 1] == " "
            and re.fullmatch(r"[а-яё]{2,6}", pieces[i + 2] or "")
            and should_join_false_space(
                left, pieces[i + 2], next_word=next_word
            )
        ):
            out.append(left + pieces[i + 2])
            i += 3
            continue
        out.append(pieces[i])
        i += 1
    return "".join(out)



def geometry_suggests_prep_split(
    char_boxes: list[tuple[str, float, float, float, float, float]],
    *,
    size_ratio: float = 1.35,
    gap_ratio: float = 1.8,
    min_gap_pt: float = 1.2,
) -> bool:
    """True if first letter looks like a drop-cap / spaced prep vs the rest.

    ``char_boxes`` — буквы слова без пробела: (char, x0, y0, x1, y1, size),
    origin top-left (PyMuPDF).
    """
    if len(char_boxes) < 3:
        return False
    first = char_boxes[0]
    if first[0] not in _PREP_LETTERS:
        return False
    if not char_boxes[1][0].islower():
        return False

    def _height(box: tuple[str, float, float, float, float, float]) -> float:
        return max(0.0, box[4] - box[2])

    rest = char_boxes[1 : min(len(char_boxes), 8)]
    heights = [_height(b) for b in rest]
    sizes = [b[5] for b in rest]
    med_h = sorted(heights)[len(heights) // 2] if heights else 0.0
    med_s = sorted(sizes)[len(sizes) // 2] if sizes else 0.0
    if med_h > 0 and _height(first) >= size_ratio * med_h:
        return True
    if med_s > 0 and first[5] >= size_ratio * med_s:
        return True

    gaps = [char_boxes[i + 1][1] - char_boxes[i][3] for i in range(1, len(rest))]
    gaps = [g for g in gaps if g > -0.5]
    if not gaps:
        return False
    med_gap = sorted(gaps)[len(gaps) // 2]
    gap0 = char_boxes[1][1] - first[3]
    if gap0 >= max(gap_ratio * max(med_gap, 0.05), min_gap_pt):
        return True
    return False



def _load_pdf_char_boxes(
    pdf_path: Path,
) -> dict[int, list[tuple[str, float, float, float, float, float]]]:
    """page_no (1-based) -> list of (char, x0, y0, x1, y1, size)."""
    import pymupdf

    by_page: dict[int, list[tuple[str, float, float, float, float, float]]] = {}
    doc = pymupdf.open(pdf_path)
    try:
        for page_idx, page in enumerate(doc, start=1):
            chars: list[tuple[str, float, float, float, float, float]] = []
            raw = page.get_text("rawdict")
            for block in raw.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        size = float(span.get("size") or 0.0)
                        for ch in span.get("chars", []) or []:
                            c = ch.get("c") or ""
                            if not c or c.isspace():
                                continue
                            bbox = ch.get("bbox")
                            if not bbox or len(bbox) != 4:
                                continue
                            x0, y0, x1, y1 = (float(v) for v in bbox)
                            chars.append((c, x0, y0, x1, y1, size))
            chars.sort(key=lambda it: (round(it[2], 1), it[1]))
            by_page[page_idx] = chars
    finally:
        doc.close()
    return by_page



def _leading_word_char_boxes(
    page_chars: list[tuple[str, float, float, float, float, float]],
    item_bbox: tuple[float, float, float, float],
    word: str,
) -> list[tuple[str, float, float, float, float, float]]:
    """Подобрать последовательность символов PDF под ведущее слово Docling."""
    if not word:
        return []
    area_item = max(
        (item_bbox[2] - item_bbox[0]) * (item_bbox[3] - item_bbox[1]), 1.0
    )
    candidates = [
        ch
        for ch in page_chars
        if _overlap_area(item_bbox, (ch[1], ch[2], ch[3], ch[4])) / area_item >= 0.0
        and _overlap_area(item_bbox, (ch[1], ch[2], ch[3], ch[4])) > 0
    ]
    if not candidates:
        return []
    # Читаем в порядке; ищем старт, где склейка букв совпадает со словом.
    letters = [ch for ch in candidates if ch[0].isalnum() or ch[0] in "ёЁ"]
    target = list(word)
    for start in range(0, max(0, len(letters) - len(target) + 1)):
        window = letters[start : start + len(target)]
        if len(window) < len(target):
            break
        if "".join(ch[0] for ch in window).lower() == word.lower():
            return window
    return []



def unglue_dropcaps_geometric(
    doc: Any,
    pdf_path: Path | str,
    *,
    size_ratio: float = 1.35,
    gap_ratio: float = 1.8,
    changes: Any | None = None,
) -> int:
    """Разрезать склеенный предлог, если PDF-геометрия подтверждает буквицу/зазор.

    Docling ``result.json`` хранит только bbox блока — посимвольные рамки
    читаются из PDF через PyMuPDF ``rawdict``.
    """
    from docling_core.types.doc import TextItem
    import pymupdf

    path = Path(pdf_path)
    if not path.is_file():
        logger.warning("Нет PDF для geometric unglue: %s", path)
        return 0

    try:
        page_chars = _load_pdf_char_boxes(path)
    except Exception as exc:
        logger.warning("Geometric unglue: не прочитал PDF (%s)", type(exc).__name__)
        return 0

    pdf = pymupdf.open(path)
    try:
        page_heights = {
            i + 1: float(pdf[i].rect.height) for i in range(len(pdf))
        }
    finally:
        pdf.close()

    changed = 0
    for item in getattr(doc, "texts", []) or []:
        if not isinstance(item, TextItem):
            continue
        raw = (item.text or "").strip()
        if not raw:
            continue
        match = _LEADING_GLUED_PREP_RE.match(raw)
        if not match:
            continue
        # Уже покрыто белым списком — можно не трогать, но геометрия не вредит.
        prep, rest = match.group(1), match.group(2)
        word = prep + rest
        prov_list = getattr(item, "prov", None) or []
        if not prov_list:
            continue
        page_no = int(prov_list[0].page_no)
        height = page_heights.get(page_no)
        if not height:
            continue
        item_bbox = _item_bbox_topleft(item, height)
        if item_bbox is None:
            continue
        boxes = _leading_word_char_boxes(
            page_chars.get(page_no, []), item_bbox, word
        )
        if not geometry_suggests_prep_split(
            boxes, size_ratio=size_ratio, gap_ratio=gap_ratio
        ):
            continue
        fixed = f"{prep} {rest}{raw[match.end() :]}"
        if fixed == item.text:
            continue
        item.text = fixed
        if hasattr(item, "orig") and isinstance(item.orig, str):
            orig_m = _LEADING_GLUED_PREP_RE.match(item.orig.strip())
            if orig_m:
                item.orig = (
                    f"{orig_m.group(1)} {orig_m.group(2)}{item.orig.strip()[orig_m.end() :]}"
                )
            else:
                item.orig = fixed
        changed += 1
        if changes is not None:
            changes.record(
                stage="postprocess",
                rule_id="unglue_dropcaps_geometric",
                decision="applied",
                old=raw,
                new=fixed,
                block_id=str(getattr(item, "self_ref", "") or ""),
                page_no=_item_page_no(item),
                evidence="буквица/зазор подтверждены геометрией PDF",
            )

    if changed:
        logger.info("Geometric unglue предлогов: %d фрагментов", changed)
    return changed



_URL_TAIL_RE = re.compile(r"https?://\S*$", flags=re.IGNORECASE)


# Продолжение URL — только «сетевые» символы, без скобок (иначе съедается « (дата…»).
_URL_CONTINUE_RE = re.compile(r"^[A-Za-z0-9._~:/?#\[\]@!$&+,;=%\-]")



def heal_url_spaces(text: str) -> str:
    """Убрать пробелы внутри URL: ``https://www. hoover`` → ``https://www.hoover``."""
    if not text or "http" not in text.lower():
        return text
    out = re.sub(r"(https?://)\s+", r"\1", text, flags=re.IGNORECASE)
    # Несколько раз: в URL могут быть несколько разрывов.
    for _ in range(6):
        nxt = re.sub(
            r"(https?://[^\s]*)\s+(?=[A-Za-z0-9._~:/?#\[\]@!$&+,;=%\-])",
            r"\1",
            out,
            flags=re.IGNORECASE,
        )
        if nxt == out:
            break
        out = nxt
    return out


__all__ = [
    "geometry_suggests_prep_split",
    "heal_url_spaces",
    "join_false_spaces_lexical",
    "join_initial_false_spaces",
    "should_join_false_space",
    "should_unglue_preposition",
    "unglue_dropcaps_geometric",
    "unglue_prepositions_lexical",
    "unglue_trailing_prepositions",
    "_ACCENT_SPACE_RE",
    "_CAPTION_SPLIT_LETTER_RE",
    "_FOOTNOTE_REF_RE",
    "_GLUED_PREP_RE",
    "_HYPHEN_BREAK_RE",
    "_SOFT_HYPHEN_RE",
    "_SOFT_HYPHENS",
]
