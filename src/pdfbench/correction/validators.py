"""Validation gates before applying model corrections."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from pdfbench.correction.schemas import Correction

_PROTECTED_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bDOI:\s*\S+", flags=re.IGNORECASE),
    re.compile(r"\b10\.\d{4,9}/\S+", flags=re.IGNORECASE),
    re.compile(r"https?://\S+", flags=re.IGNORECASE),
    re.compile(r"\b[\w.+-]+@[\w.-]+\.\w+\b"),
    re.compile(r"\bУДК\s+[\d.:\-—–/]+", flags=re.IGNORECASE),
    re.compile(r"\bГРНТИ\s+[\d.\-—–]+", flags=re.IGNORECASE),
    re.compile(r"\[\s*\d+(?:\s*[–—,-]\s*\d+)*\s*\]"),
    re.compile(r"\[\s*Там\s+же\s*\]", flags=re.IGNORECASE),
    re.compile(r"\b\d{1,4}(?:[.,]\d+)?\b"),
    re.compile(r"\b\d{1,4}\s*[–—-]\s*\d{1,4}\b"),
    re.compile(r"[α-ωΑ-Ω]+"),
]

_SPACE_CATEGORIES = {"missing_space", "false_space"}
_HYPHEN_CHARS_RE = re.compile(r"[\u00ad\u2010\u2011\u2012\u2013\u2014\-]")
_DASH_SPACING_OLD_RE = re.compile(r"\S\s+[\-–—]\s+\S")
_DASH_COLLAPSED_RE = re.compile(r"\S[\-–—]\S")
_LATINISH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9./_\-]*$")
# Приставки: missing_space после них часто ломает цельные слова («нетелеологично»).
_AFFIX_PREFIXES = {
    "не",
    "по",
    "без",
    "сверх",
    "анти",
    "противо",
    "меж",
    "внутри",
    "вне",
    "над",
    "под",
}


def extract_protected_tokens(text: str) -> list[str]:
    found: list[str] = []
    for pattern in _PROTECTED_PATTERNS:
        found.extend(pattern.findall(text))
    return found


def protected_tokens_preserved(old: str, new: str) -> bool:
    for token in extract_protected_tokens(old):
        if token and token not in new:
            return False
    return True


def protected_tokens_changed(old: str, new: str) -> str | None:
    """P03: защищённые токены нельзя ни удалить, ни добавить.

    Возвращает причину отказа или ``None``, если мультимножества совпадают.
    """
    old_tokens = Counter(extract_protected_tokens(old))
    new_tokens = Counter(extract_protected_tokens(new))
    removed = old_tokens - new_tokens
    added = new_tokens - old_tokens
    if removed:
        return f"protected token removed: {min(removed)}"
    if added:
        return f"protected token added: {min(added)}"
    return None


def strip_whitespace(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def is_whitespace_only_edit(old: str, new: str) -> bool:
    """True iff old/new differ only by whitespace (proof for space categories)."""
    if old == new:
        return False
    return strip_whitespace(old) == strip_whitespace(new)


def reclassify_whitespace_category(correction: Correction) -> Correction:
    """Force missing/false_space when the edit is whitespace-only.

    Models often label glued-prep / split-word fixes as ocr_typo; validators
    then reject them. Structural proof overrides the model label.
    """
    if not is_whitespace_only_edit(correction.old, correction.new):
        return correction
    old_ws = len(correction.old) - len(strip_whitespace(correction.old))
    new_ws = len(correction.new) - len(strip_whitespace(correction.new))
    category = "false_space" if old_ws > new_ws else "missing_space"
    if correction.category == category:
        return correction
    return correction.model_copy(update={"category": category})


def is_hyphenation_edit(old: str, new: str) -> bool:
    """True iff difference is only soft/hard hyphens and surrounding spaces."""
    if old == new:
        return False

    def _norm(text: str) -> str:
        out = _HYPHEN_CHARS_RE.sub("", text or "")
        return strip_whitespace(out)

    return _norm(old) == _norm(new)


def is_hyphenation_join_edit(old: str, new: str) -> bool:
    """True iff hyphenation edit joins a broken word (removes hyphens), not adds them."""
    if not is_hyphenation_edit(old, new):
        return False
    old_h = len(_HYPHEN_CHARS_RE.findall(old or ""))
    new_h = len(_HYPHEN_CHARS_RE.findall(new or ""))
    return old_h > new_h


def collapses_dash_spacing(old: str, new: str) -> bool:
    """True when edit only removes spaces around a dash (``XX - yy`` → ``XX-yy``)."""
    if not is_whitespace_only_edit(old, new):
        return False
    return bool(_DASH_SPACING_OLD_RE.search(old)) and bool(
        _DASH_COLLAPSED_RE.search(new)
    )


def is_latin_or_url_token(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if re.search(r"https?://|www\.", t, flags=re.IGNORECASE):
        return True
    return bool(_LATINISH_RE.fullmatch(t))


def is_affix_lexeme_split(old: str, new: str) -> bool:
    """True if missing_space splits a prefix like ``не`` from a real continuation.

    Blocks ``нетелеологично`` → ``не телеологично``.
    """
    if not is_whitespace_only_edit(old, new):
        return False
    parts = new.split()
    if len(parts) != 2:
        return False
    left, right = parts[0], parts[1]
    if (left + right).replace("ё", "е").lower() != old.replace(" ", "").replace(
        "ё", "е"
    ).lower():
        return False
    if left.lower() not in _AFFIX_PREFIXES:
        return False
    # Академические термины часто вне словаря («нетелеологично») — всё равно
    # не режем приставку не/по/без… от хвоста длиной ≥5.
    return len(right) >= 5


def change_ratio(old: str, new: str) -> float:
    if not old and not new:
        return 0.0
    if not old:
        return 1.0
    from difflib import SequenceMatcher

    return 1.0 - SequenceMatcher(None, old, new).ratio()


def count_sentences(text: str) -> int:
    parts = re.split(r"[.!?…]+", text.strip())
    return sum(1 for p in parts if p.strip())


@dataclass
class ValidationResult:
    ok: bool
    reason: str = ""


def validate_correction(
    *,
    block_text: str,
    correction: Correction,
    max_change_ratio: float,
    auto_categories: set[str],
    textlayer_confirms: bool | None = None,
) -> ValidationResult:
    if correction.old == correction.new:
        return ValidationResult(False, "no-op correction")
    if correction.old not in block_text:
        return ValidationResult(False, "old not found in block")
    if block_text.count(correction.old) != 1:
        return ValidationResult(False, "old occurs more than once")
    protected_reason = protected_tokens_changed(
        block_text, block_text.replace(correction.old, correction.new, 1)
    )
    if protected_reason:
        return ValidationResult(False, protected_reason)

    # Do not trust model category labels without structural proof.
    if correction.category in _SPACE_CATEGORIES:
        if not is_whitespace_only_edit(correction.old, correction.new):
            return ValidationResult(
                False,
                "category claims space edit but non-whitespace chars differ",
            )
        if collapses_dash_spacing(correction.old, correction.new):
            return ValidationResult(
                False,
                "spaces around dashes are not false_space fixes",
            )
        if correction.category == "missing_space" and is_affix_lexeme_split(
            correction.old, correction.new
        ):
            return ValidationResult(
                False,
                "refusing to split affix from lexeme (e.g. нетелеологично)",
            )
    elif correction.category == "hyphenation":
        if not is_hyphenation_edit(correction.old, correction.new):
            return ValidationResult(
                False,
                "category claims hyphenation but edit is not hyphen-only",
            )
        if not is_hyphenation_join_edit(correction.old, correction.new):
            return ValidationResult(
                False,
                "hyphenation only allowed for joining broken words, not inserting hyphens",
            )

    if correction.category in {
        "ocr_typo",
        "hyphenation",
        "punctuation",
    } and (
        is_latin_or_url_token(correction.old)
        or is_latin_or_url_token(correction.new)
    ):
        return ValidationResult(
            False,
            "latin/url tokens are not auto-corrected",
        )

    ratio = change_ratio(correction.old, correction.new)
    if ratio > max_change_ratio:
        return ValidationResult(False, f"change_ratio {ratio:.3f} > {max_change_ratio}")

    if count_sentences(correction.new) > count_sentences(correction.old) + (
        1 if correction.operation == "merge_with_next" else 0
    ):
        return ValidationResult(False, "new sentence introduced")

    # Substantial deletion: new much shorter than old for replace.
    if correction.operation == "replace" and len(correction.new) < 0.5 * max(
        len(correction.old), 1
    ):
        return ValidationResult(False, "substantial text deleted")

    if correction.category not in auto_categories:
        # ocr_typo / punctuation need text-layer confirmation when available.
        if correction.category in {"ocr_typo", "punctuation"}:
            if textlayer_confirms is False or textlayer_confirms is None:
                return ValidationResult(
                    False,
                    "ocr_typo/punctuation requires textlayer confirmation",
                )
        else:
            return ValidationResult(
                False,
                f"category {correction.category} not auto-applied",
            )

    return ValidationResult(True)
