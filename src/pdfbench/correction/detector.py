"""Heuristic detector of suspicious extraction artifacts."""

from __future__ import annotations

import re
from typing import Any

_FALSE_SPACE_HINT_RE = re.compile(
    r"\b("
    r"буду\s+щее|про\s+цессов|вме\s+сто|присут\s+ствия|"
    r"рассмот\s+ре|социальн\s+ой|темпоральн\s+ост|"
    r"[А-Яа-яЁё]{2,5}\s+[а-яё]{2,4}"
    r")\b",
    flags=re.IGNORECASE,
)
_HYPHEN_SPACE_RE = re.compile(
    r"(?<=[А-Яа-яЁёA-Za-z])\s*-\s+(?=[а-яёa-z])"
)
# Glued preposition + word without space (extraction drop-cap damage).
_GLUED_PREP_NOSPACE_RE = re.compile(
    r"\b("
    r"Встатье|Врамках|Вхристианской|Вспециальной|Винтернальной|"
    r"Крусской|Содной|Воснове|Вкачестве|Вотношении|Кпроблеме|"
    r"Вконтексте|Впроцессе|Врезультате|Вусловиях"
    r")\b"
)
# Broader glued prep: single letter + lowercase body, excluding known real words.
_GLUED_GENERIC_RE = re.compile(r"\b([ВвКкСсОоУу])([а-яё]{5,})\b")
_REAL_WORDS_AFTER_PREP = {
    "месте",
    "местес",
    "ечером",
    "огда",
    "онечно",
    "оторый",
    "оторая",
    "оторые",
    "вобода",
    "вободы",
    "оциальной",
    "овременной",
    "овременная",
}
_META_GLUE_RE = re.compile(r"[А-Яа-я]{2,}(?:Индекс\s+)?УДК", flags=re.IGNORECASE)
_REPEAT_RE = re.compile(r"(.{8,}?)\1")
_SENTENCE_END_RE = re.compile(r"[.!?…»\"]\s*$")

SKIP_LABELS = {
    "page_header",
    "page_footer",
    "section_header",
    "title",
    "caption",
    "footnote",
    "formula",
    "equation",
    "table",
    "picture",
    "figure",
    "reference",
    "code",
    "checkbox",
    "key_value_area",
}


def _label_value(label: Any) -> str:
    if label is None:
        return ""
    return str(getattr(label, "value", label)).lower()


def is_eligible_text_block(item: Any) -> bool:
    label = _label_value(getattr(item, "label", None))
    if label in SKIP_LABELS:
        return False
    text = (getattr(item, "text", None) or "").strip()
    if not text:
        return False
    if re.fullmatch(r"(?i)(удк|грнти|doi)[\s:].+", text):
        return False
    if re.fullmatch(r"https?://\S+", text):
        return False
    if re.fullmatch(r"[\w.+-]+@[\w.-]+\.\w+", text):
        return False
    if re.fullmatch(r"\d{1,4}", text):
        return False
    return label in {"text", "paragraph", "list_item", ""}


def _has_glued_prep(text: str) -> bool:
    if _GLUED_PREP_NOSPACE_RE.search(text):
        return True
    for match in _GLUED_GENERIC_RE.finditer(text):
        rest = match.group(2).lower()
        if rest in _REAL_WORDS_AFTER_PREP:
            continue
        # Prefer cases that look like prep + independent word start.
        if rest.startswith(
            (
                "стать",
                "рамк",
                "христ",
                "спец",
                "интерн",
                "русск",
                "основ",
                "качест",
                "отнош",
                "контек",
                "процес",
                "результ",
                "услов",
            )
        ):
            return True
    return False


def looks_suspicious(
    text: str,
    *,
    previous_text: str | None = None,
    next_text: str | None = None,
) -> bool:
    t = (text or "").strip()
    if not t:
        return False

    if _has_glued_prep(t):
        return True
    if _FALSE_SPACE_HINT_RE.search(t):
        return True
    if _HYPHEN_SPACE_RE.search(t):
        return True
    if t[:1].islower():
        return True
    if previous_text:
        prev = previous_text.rstrip()
        if prev and not _SENTENCE_END_RE.search(prev):
            if t[:1].islower() or t[:1].isdigit():
                return True
    if next_text and next_text.lstrip()[:1].islower() and not _SENTENCE_END_RE.search(t):
        return True
    if _META_GLUE_RE.search(t):
        return True
    if _REPEAT_RE.search(t):
        return True
    if previous_text and next_text:
        if len(t) < 40 and len(previous_text) > 120 and len(next_text) > 120:
            return True
    return False
