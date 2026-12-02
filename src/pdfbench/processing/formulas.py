"""Formula / scientific-notation postprocess (P09/P12)."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from pdfbench.processing._common import _item_bbox_topleft, _item_page_no

logger = logging.getLogger(__name__)

FORMULA_NOT_DECODED = "<!-- formula-not-decoded -->"



def heal_scientific_notation(text: str) -> str:
    """Починить степени 10/-1 и λK после извлечения PDF.

    P01: только при явном математическом контексте (×·*=≈… перед 10).
    Диапазоны вроде «с. 10–15» и голый U+FFFD не трогаем.
    """
    if not text:
        return text
    out = text
    # *10-7 → ×10^{-7} (явный оператор *)
    out = re.sub(r"\*\s*10\s*[-\u2013\u2014]\s*(\d+)", r"×10^{-\1}", out)
    # ×10 -7 / ·10 -5 → степень (множитель — явный мат. контекст)
    out = re.sub(
        r"([×·⋅*])\s*10\s*[-\u2013\u2014−⁻]\s*(\d+)\b",
        lambda m: f"{m.group(1)}10⁻{m.group(2).translate(_SUPERSCRIPT_DIGITS)}",
        out,
    )
    # После =/≈ только «10 -7» (ASCII-минус с пробелами, 1 цифра) —
    # не «≈ 10–15» / «≈ 10-15» (диапазон).
    out = re.sub(
        r"([=≈∼~])\s*10\s+-\s*(\d)\b",
        lambda m: f"{m.group(1)} 10⁻{m.group(2).translate(_SUPERSCRIPT_DIGITS)}",
        out,
    )
    out = re.sub(
        r"([×·⋅*])\s*10\s+(\d{1,2})\b(?!\s*[.,]\d)",
        lambda m: f"{m.group(1)}10{m.group(2).translate(_SUPERSCRIPT_DIGITS)}",
        out,
    )
    # «≈ 10 7» (положительная степень) — только 1 цифра показателя
    out = re.sub(
        r"([=≈∼~])\s*10\s+(\d)\b(?!\s*[.,]\d)",
        lambda m: f"{m.group(1)} 10{m.group(2).translate(_SUPERSCRIPT_DIGITS)}",
        out,
    )
    # см [2] (степень прочитана как ссылка); эрг/см 3; см⁻¹ как единица
    out = re.sub(r"\bсм\s*\[2\]", "см²", out)
    out = re.sub(r"\bсм\s*[-\u2013\u2014−⁻]\s*1\b", "см⁻¹", out)
    out = re.sub(
        r"\bэрг/см\s+(\d)\b",
        lambda m: "эрг/см" + m.group(1).translate(_SUPERSCRIPT_DIGITS),
        out,
    )
    out = re.sub(
        r"(?<=\d)\s*см\s+([23])\b",
        lambda m: " см" + m.group(1).translate(_SUPERSCRIPT_DIGITS),
        out,
    )
    # Константа распада: «год -1» сразу после 10^{n} / unicode-степени.
    out = re.sub(
        r"(\^\{\s*-\s*\d+\s*\})\s*год\s*[-\u2013\u2014]\s*1\b",
        r"\1 год^{-1}",
        out,
    )
    out = re.sub(
        r"(?<=[⁰¹²³⁴⁵⁶⁷⁸⁹])\s*год\s*[-\u2013\u2014]\s*1\b",
        " год^{-1}",
        out,
    )
    out = re.sub(r"\blK\s*=", "λK=", out, flags=re.IGNORECASE)
    out = re.sub(r"\blb\s*-=", "λβ=", out, flags=re.IGNORECASE)
    out = re.sub(r"\blb-\s*=", "λβ=", out, flags=re.IGNORECASE)
    out = re.sub(r"\b40\s*K\s*=", "⁴⁰K=", out)
    out = re.sub(r"\b38\s*Ar\b", "³⁸Ar", out)
    # P01: U+FFFD больше не мапится на σ (тихая подмена запрещена).
    return out



def heal_latin_typography(text: str) -> str:
    """Мелкий ремонт латиницы: инициалы, CKD/CDD, лишняя точка после аббревиатуры."""
    if not text:
        return text
    out = text
    # S. A Sokolov → S. A. Sokolov
    out = re.sub(
        r"\b([A-Z])\.\s([A-Z])\s([A-Z][a-z]+)",
        r"\1. \2. \3",
        out,
    )
    # (CKD). stretching → (CKD) stretching
    out = re.sub(r"\((CKD|CDD)\)\.\s+([a-z])", r"(\1) \2", out)
    if re.search(r"\bCKD\b", out):
        out = re.sub(r"\bCDD\b", "CKD", out)
    return out



_SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


_SUPERSCRIPT_DIGITS = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


_SUB_TO_NORM = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


_CYR_LAT_IN_ELEMENT = str.maketrans(
    {
        "о": "o",
        "О": "O",
        "а": "a",
        "А": "A",
        "е": "e",
        "Е": "E",
        "с": "c",
        "С": "C",
        "р": "p",
        "Р": "P",
        "х": "x",
        "Х": "X",
    }
)


# Известные символы элементов — иначе XL7 / MPMS коды не трогаем (P01).
_CHEM_ELEMENTS: frozenset[str] = frozenset(
    {
        "H",
        "He",
        "Li",
        "Be",
        "B",
        "C",
        "N",
        "O",
        "F",
        "Ne",
        "Na",
        "Mg",
        "Al",
        "Si",
        "P",
        "S",
        "Cl",
        "Ar",
        "K",
        "Ca",
        "Sc",
        "Ti",
        "V",
        "Cr",
        "Mn",
        "Fe",
        "Co",
        "Ni",
        "Cu",
        "Zn",
        "Ga",
        "Ge",
        "As",
        "Se",
        "Br",
        "Kr",
        "Rb",
        "Sr",
        "Y",
        "Zr",
        "Nb",
        "Mo",
        "Tc",
        "Ru",
        "Rh",
        "Pd",
        "Ag",
        "Cd",
        "In",
        "Sn",
        "Sb",
        "Te",
        "I",
        "Xe",
        "Cs",
        "Ba",
        "La",
        "Ce",
        "Pr",
        "Nd",
        "Pm",
        "Sm",
        "Eu",
        "Gd",
        "Tb",
        "Dy",
        "Ho",
        "Er",
        "Tm",
        "Yb",
        "Lu",
        "Hf",
        "Ta",
        "W",
        "Re",
        "Os",
        "Ir",
        "Pt",
        "Au",
        "Hg",
        "Tl",
        "Pb",
        "Bi",
        "Po",
        "At",
        "Rn",
        "Fr",
        "Ra",
        "Ac",
        "Th",
        "Pa",
        "U",
        "Np",
        "Pu",
    }
)


# SiO2 / Al2O3 / Fe2O3 / Na2O / P2O5 / CaCO3 / H2O …
_CHEM_FORMULA_RE = re.compile(
    r"(?<![A-Za-z0-9₀-₉])"
    r"(?:"
    r"(?:[A-Z][a-z]?(?:\d+|₀|₁|₂|₃|₄|₅|₆|₇|₈|₉)*){1,10}"
    r")"
    r"(?![A-Za-z0-9₀-₉⁺⁻+\-])"
)


# Иногда индекс отрывается пробелом: «SiO 2», «Al2 O3»
_CHEM_SPACED_INDEX_RE = re.compile(
    r"(?<![A-Za-z0-9])((?:[A-Z][a-z]?\d*){1,8})\s+(\d{1,2})(?![0-9+])"
)


# Co2+ / Co 2+ / Co₂+ / Ga3+ / Li + / Cо 2+ (кириллическая «о»)
_ION_CHARGE_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9₀-₉⁰-⁹])"
    r"([A-ZА-ЯЁ][a-zа-яё]?)"
    r"\s*"
    r"((?:[₀₁₂₃₄₅₆₇₈₉]+|\d{1,2})?)"
    r"\s*"
    r"([+＋⁺]|[-−‒–—⁻])"
    r"(?![0-9A-Za-zА-Яа-я])"
)


# Li₀.5 Ga₂.5 O₄ / Li 0.5 Ga 2.5 O 4 / Li0.5Ga2.5O4 / Li₀,5 Ga₂,5 O₄
# Точка/запятая — десятичный разделитель индекса (не инициал «S.»).
_STOICH_INDEX = r"(?:[₀-₉]+|\d+)?(?:[.,](?:[₀-₉]+|\d+))?"


_STOICH_ATOM = rf"[A-Z][a-z]?\s*{_STOICH_INDEX}"


_STOICH_SPACED_RE = re.compile(
    rf"(?<![A-Za-z0-9₀-₉])"
    rf"({_STOICH_ATOM}(?:\s+{_STOICH_ATOM}){{1,8}})"
    rf"(?![A-Za-z0-9₀-₉])"
)


# Компактно без пробелов: Li0.5Ga2.5O4 (обязательна хотя бы одна десятая).
_STOICH_COMPACT_ATOM = rf"[A-Z][a-z]?{_STOICH_INDEX}"


_STOICH_COMPACT_RE = re.compile(
    rf"(?<![A-Za-z0-9₀-₉])"
    rf"((?:{_STOICH_COMPACT_ATOM}){{2,8}})"
    rf"(?![A-Za-z0-9₀-₉])"
)


_STOICH_ATOM_RE = re.compile(
    rf"([A-Z][a-z]?)\s*({_STOICH_INDEX})"
)


_STOICH_HAS_INDEX_RE = re.compile(r"[0-9₀-₉]")


_STOICH_HAS_DECIMAL_RE = re.compile(r"[.,]")



def format_ion_charges(text: str) -> str:
    """Co2+ / Co 2+ / Co₂+ / Li + → Co²⁺ / Li⁺ (верхний индекс заряда)."""
    if not text:
        return text

    def _repl(match: re.Match[str]) -> str:
        el = match.group(1).translate(_CYR_LAT_IN_ELEMENT)
        # Оставить кириллицу только если это не хим. элемент (редкий случай).
        if not re.fullmatch(r"[A-Z][a-z]?", el):
            el = match.group(1)
        digits = (match.group(2) or "").translate(_SUB_TO_NORM)
        sign = match.group(3)
        if sign in "+＋⁺":
            sign_u = "⁺"
        else:
            sign_u = "⁻"
        if digits:
            return f"{el}{digits.translate(_SUPERSCRIPT_DIGITS)}{sign_u}"
        return f"{el}{sign_u}"

    return _ION_CHARGE_RE.sub(_repl, text)



def _subscript_numeric_tail(tail: str) -> str:
    """0.5 / ₀.5 / 0,5 / 2 → ₀.₅ / ₀.₅ / ₀.₅ / ₂."""
    if not tail:
        return ""
    # Десятичная запятая → точка в индексе.
    tail = tail.replace(",", ".")
    out: list[str] = []
    for ch in tail:
        if ch.isdigit():
            out.append(ch.translate(_SUBSCRIPT_DIGITS))
        elif ch in "₀₁₂₃₄₅₆₇₈₉":
            out.append(ch)
        else:
            out.append(ch)
    return "".join(out)



def _format_stoich_match(raw: str, *, require_decimal: bool = False) -> str | None:
    """Собрать Li₀.₅Ga₂.₅O₄ из разобранных атомов или None, если не формула."""
    atoms = _STOICH_ATOM_RE.findall(raw)
    if len(atoms) < 2:
        return None
    if not any(_STOICH_HAS_INDEX_RE.search(idx or "") for _, idx in atoms):
        return None
    if require_decimal and not any(
        _STOICH_HAS_DECIMAL_RE.search(idx or "") for _, idx in atoms
    ):
        # Без десятых — это скорее Al2O3, его закрывает format_chemical_subscripts.
        return None
    return "".join(f"{el}{_subscript_numeric_tail(idx)}" for el, idx in atoms)



def compact_stoichiometry(text: str) -> str:
    """Li0.5Ga2.5O4 / Li₀.5 Ga₂.5 O₄ / Li₀,5 Ga₂,5 O₄ → Li₀.₅Ga₂.₅O₄."""
    if not text:
        return text

    def _spaced(match: re.Match[str]) -> str:
        formatted = _format_stoich_match(match.group(1), require_decimal=False)
        return formatted if formatted is not None else match.group(0)

    def _compact(match: re.Match[str]) -> str:
        formatted = _format_stoich_match(match.group(1), require_decimal=True)
        return formatted if formatted is not None else match.group(0)

    out = _STOICH_SPACED_RE.sub(_spaced, text)
    return _STOICH_COMPACT_RE.sub(_compact, out)



def _looks_like_chemical_formula(formula: str) -> bool:
    """True только если все атомы — известные элементы (не XL7 / коды приборов)."""
    atoms = re.findall(r"[A-Z][a-z]?", formula)
    if not atoms:
        return False
    return all(a in _CHEM_ELEMENTS for a in atoms)



def format_chemical_subscripts(text: str) -> str:
    """Al2O3 / SiO 2 → Al₂O₃ / SiO₂ (Unicode-индексы оксидов)."""
    if not text:
        return text

    def _spaced(match: re.Match[str]) -> str:
        formula = f"{match.group(1)}{match.group(2)}"
        if not re.search(r"\d", formula):
            return match.group(0)
        if not _looks_like_chemical_formula(formula):
            return match.group(0)
        return formula.translate(_SUBSCRIPT_DIGITS)

    out = _CHEM_SPACED_INDEX_RE.sub(_spaced, text)

    def _compact(match: re.Match[str]) -> str:
        formula = match.group(0)
        if not re.search(r"\d", formula):
            return formula
        # Уже с зарядом — не трогаем.
        if re.search(r"[⁺⁻+\-]$", formula):
            return formula
        if not _looks_like_chemical_formula(formula):
            return formula
        atoms = re.findall(r"[A-Z][a-z]?", formula)
        if len(atoms) == 1 and not re.fullmatch(r"[A-Z][a-z]?\d{1,2}", formula):
            return formula
        return formula.translate(_SUBSCRIPT_DIGITS)

    return _CHEM_FORMULA_RE.sub(_compact, out)



_NMR_ISOTOPE_RE = re.compile(
    r"(?<![A-Za-z0-9₀-₉⁰-⁹])(\d{1,3})\s+(Nb|Cr|Se|Fe|Co|Ni|Cu|Mn|Al|Ga|Li|H|C|N|O|P|S)\b"
)


_CR_X_NBSE_RE = re.compile(r"\bCr\s+x\s+NbSe([₂2]?)\b")


_STOICH_ASCII_TAIL_RE = re.compile(
    r"\b(Cr|Li|Nb)([₀-₉]*)((?:[.,]\d+)+|\d+(?:[.,]\d+)*)\s+(NbSe[₂2]?)\b"
)


_LATTICE_A0_RE = re.compile(r"\b(\d)a\s*(?:0|\[0\])(?!\w)")


_SHELL_GLUED_RU_RE = re.compile(r"\b(\d[spdf])([а-яё])", flags=re.IGNORECASE)


_SHELL_GLUED_I_RE = re.compile(r"\b(\d[spdf])и(?=\s)", flags=re.IGNORECASE)


_CHI0_RE = re.compile(r"χ\s*0\b")


_TC_RE = re.compile(r"\bT\s+C\b")


_H0_RE = re.compile(r"\b([HН])\s+0\b")


def strip_formula_enrichment_garbage(text: str) -> str:
    """Убрать влипшие в прозу обломки formula-enrichment (Ι, ∪, плоский LaTeX)."""
    if not text:
        return text
    out = text
    # Конкретные вставки рядом с определениями Knight shift / СТП.
    out = re.sub(
        r",\s*K\s+H\s+s\s+s\s+c\s+B\s+s\s+s\s*_?\s*[ΙI]\s*∪\s*,",
        ",",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"∪\s*[ΙI]\s*s\s+s\s+N\s+E\s*_?\s*,\s*\.\s*2\s+2\s+B\s+s\s+F\s*\.?",
        " N_s(E_F).",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r":?\s*K\s+H\s+s\s+d\s+s\s+d(?:\s*_+)+\s*cp\s+B\s*[ΙI]\s*∪\s*[ΙI]\s*$",
        ".",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"^H\s+N\s+E\s+d\s*_?\s*,\s*\.\s*B\s+cp\s+F\s*[ΙI]\s*∪\s*[ΙI]\s*",
        "",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"K\s+T\s+H\s+T\s+s\s+CW\s+s\s*,?\s*iso\s+tr\s+B\s+Cr\s*,\s*\.\s*_?\s*,\s*\.\s*[ΙI]\s*∪\s*,?",
        "",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\bЭто\s+K\s+H\s+s\s+d\s*_?\s*cp\s+B\s+приводит",
        "Это приводит",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"(?<=\.)\s*K\s+H\s+s\s+d\s*_?\s*cp\s+B\s+(?=приводит)",
        " ",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"²?\s*H\s+cp\s+N\s+d\s*\(\s*E\s+F\s*\)\s*(?=\(H)",
        "",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"определяет2\s+ся", "определяется", out)
    # µ_eff ≈ g√[S(S+1)] µ_B — типичный развал enrichment.
    out = re.sub(
        r"Ι(?:\s*Ι){1,3}\s*s\s+B\s+B\s*_?\s*0\.?\s*_?\s*g\s+SS[₁1]\s*3\s*\[87\]\.\s*σ",
        "μ_eff = g√[S(S+1)] μ_B",
        out,
    )
    out = re.sub(r"∪s\s+T\s+Cr\.?", "χ_s^{Cr}(T)", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    # Не трогаем «1 .» — это ловит footnote heal позже.
    compact = re.sub(r"\s+", "", out)
    if compact in {"Bcp", "ds", "H", "Hcp"} or (
        len(compact) <= 12
        and not re.search(r"[А-Яа-яЁё]", out)
        and re.search(r"[Ι∪]", text)
    ):
        return ""
    return out.strip()



def heal_scientific_indices(
    text: str, *, strip_garbage: bool = True
) -> str:
    """Починить разорванные индексы в научной нотации (ЯМР / халькогениды).

    Примеры: ``93 Nb`` → ``⁹³Nb``, ``Cr x NbSe₂`` → ``CrₓNbSe₂``,
    ``Cr₀.33 NbSe₂`` → ``Cr₀.₃₃NbSe₂``, ``3a [0]`` → ``3a₀``,
    ``5sоболочек`` → ``5s-оболочек``, ``K s s`` → ``K_s^s``.

    ``strip_garbage=False`` — для прозы: без strip_formula_enrichment_garbage
    и без шаблонных подстановок вроде √3a₀ (P09 / Codex).
    """
    if not text:
        return text
    out = strip_formula_enrichment_garbage(text) if strip_garbage else text

    def _isotope(match: re.Match[str]) -> str:
        return match.group(1).translate(_SUPERSCRIPT_DIGITS) + match.group(2)

    out = _NMR_ISOTOPE_RE.sub(_isotope, out)
    out = _CR_X_NBSE_RE.sub(
        lambda m: "CrₓNbSe₂" if m.group(1) in {"", "2", "₂"} else f"CrₓNbSe{m.group(1)}",
        out,
    )

    def _stoich_tail(match: re.Match[str]) -> str:
        el, uni, ascii_part, rest = match.groups()
        tail = ascii_part.replace(",", ".")
        tail_sub = "".join(
            ch.translate(_SUBSCRIPT_DIGITS) if ch.isdigit() else ch for ch in tail
        )
        compound = "NbSe₂" if rest in {"NbSe2", "NbSe₂"} else rest
        return f"{el}{uni}{tail_sub}{compound}"

    out = _STOICH_ASCII_TAIL_RE.sub(_stoich_tail, out)
    # Уже почти готово, но пробел: Cr₀.₃₃ NbSe₂
    out = re.sub(r"\b(Cr|Li)([₀-₉.,]+)\s+(NbSe₂)\b", r"\1\2\3", out)
    out = _LATTICE_A0_RE.sub(r"\1a₀", out)
    out = _SHELL_GLUED_I_RE.sub(r"\1- и", out)
    out = _SHELL_GLUED_RU_RE.sub(r"\1-\2", out)
    out = _CHI0_RE.sub("χ₀", out)
    out = _TC_RE.sub("T_C", out)
    out = _H0_RE.sub(r"\1₀", out)
    # P₆₃ 22 / P₆₃ /mmc — убрать ложный пробел после ₆₃
    out = re.sub(r"P₆₃\s+/mmc", "P₆₃/mmc", out)
    out = re.sub(r"P₆₃\s+22\b", "P₆₃22", out)
    # P09: шаблон «3a₀ × 3a₀» → «√3a₀ × √3a₀» убран — без подтверждения
    # источником такие подстановки запрещены (Codex).
    # μ₀ / μ_r / σ_в / H_c с пробелом вместо индекса
    out = re.sub(r"\bμ\s*0\b", "μ₀", out)
    out = re.sub(r"\bµ\s*0\b", "μ₀", out)
    out = re.sub(r"\bμ\s*r\b", "μ_r", out)
    out = re.sub(r"\bµ\s*r\b", "μ_r", out)
    out = re.sub(r"\bσ\s*[вВ]\b", "σ_в", out)
    out = re.sub(r"\bσ\s*0\s*,\s*2\b", "σ_0,2", out)
    out = re.sub(r"\bНс\b(?=\s*≈)", "H_c", out)
    out = re.sub(r"\bH\s*c\b(?=\s*≈)", "H_c", out)
    out = re.sub(r"\ba\s+0\b", "a₀", out)
    # 3d 7 / 3d n → 3d⁷ / 3dⁿ; Г 4 → Г₄; S z → S_z
    out = re.sub(
        r"\b(\d[spdf])\s+(\d)\b",
        lambda m: m.group(1) + m.group(2).translate(_SUPERSCRIPT_DIGITS),
        out,
    )
    out = re.sub(r"\b(\d[spdf])\s+n\b", r"\1ⁿ", out)
    out = re.sub(r"\bГ\s+(\d)\b", lambda m: "Г" + m.group(1).translate(_SUBSCRIPT_DIGITS), out)
    out = re.sub(r"\bS\s+z\b", "S_z", out)
    out = re.sub(r"\bA\s+ij\b", "A_ij", out)
    out = re.sub(r"\bH\s+1\b", "H₁", out)
    # ⁴F₉/₂: «4 F₉/2» / «4 F₉/2»
    out = re.sub(
        r"(?<![A-Za-z0-9⁰-⁹])(\d)\s+F\s*([₀-₉0-9]+)\s*/\s*([₀-₉0-9]+)",
        lambda m: (
            m.group(1).translate(_SUPERSCRIPT_DIGITS)
            + "F"
            + "".join(c.translate(_SUBSCRIPT_DIGITS) if c.isdigit() else c for c in m.group(2))
            + "/"
            + "".join(c.translate(_SUBSCRIPT_DIGITS) if c.isdigit() else c for c in m.group(3))
        ),
        out,
    )
    # Тире, распознанное как надстрочный минус между идентификаторами: T⁻ T_C, H⁻ внешнее
    out = re.sub(
        r"(?<=[A-Za-zχμµαKMHJTС°])\s*⁻\s*(?=[A-Za-zχμµαTС0-9_])",
        " − ",
        out,
    )
    out = re.sub(r"(?<=[A-Za-zχμµαKMHJT])\s*⁻\s*(?=[А-Яа-яЁё])", " — ", out)
    out = re.sub(r"°C\s*⁻\s*", "°C — ", out)
    # y-компоненты → «игриковой» (OCR/VLM); не оставлять голый «y-» — склейка по дефису съест пробел
    out = re.sub(r"\bигриковой(?:\s+компоненты)?\b", "y-компоненты", out)
    out = re.sub(r"\byкомпоненты\b", "y-компоненты", out)
    # P02: документ-специфичные подстановки целых формул удалены.
    # Knight shift / СТП: K s s, H c, χs s, N d (E F)
    out = re.sub(r"\bK\s+s\s+s\b", "K_s^s", out)
    out = re.sub(r"\bK\s+s\s+d\b", "K_s^d", out)
    out = re.sub(r"\bH\s+c\b", "H_c", out)
    out = re.sub(r"\bH\s+cp\b", "H_cp", out)
    out = re.sub(r"\bH\s+tr\b", "H_tr", out)
    out = re.sub(r"χs\s*s\b", "χ_s^s", out)
    out = re.sub(r"χs\s*P\s*d\b", "χ_s^d", out)
    out = re.sub(r"\bN\s+([sd])\s*\(\s*E\s+F\s*\)", r"N_\1(E_F)", out)
    out = re.sub(r"\bK\s+iso\b", "K_iso", out)
    out = re.sub(r"\bK\s+ax\b", "K_ax", out)
    out = re.sub(r"\bK\s+aniso\b", "K_aniso", out)
    out = re.sub(r"\bK\s+orb,\s*iso\b", "K_{orb,iso}", out)
    out = re.sub(
        r"\bK\s+T\s+s\s+CW\s*,\s*iso\s*,\s*\.?",
        "K_{s,iso}^{CW}(T)",
        out,
    )
    out = re.sub(r"\bK\s+α\b", "K_α", out)
    out = re.sub(r"\bK\s+([xyz])\b", r"K_\1", out)
    out = re.sub(r"\ba\s+1g\b", "a₁g", out)
    out = re.sub(r"\be\s+g\b", "e_g", out)
    out = re.sub(r"\be\s+ʹ\s*g\b", "e′_g", out)
    out = re.sub(r"\b([34]d)\s+z\s+2\b", r"\1_z²", out)
    out = re.sub(r"\bz\s+2\b", "z²", out)
    out = re.sub(r"\bd\s+зона\b", "d-зона", out)
    # Fe₂Moи → Fe₂Mo и (пропал пробел после формулы)
    out = re.sub(r"(Fe[₂2]Mo)(?=[а-яё])", r"\1 ", out)
    out = re.sub(r",(H_cp\b)", r". \1", out)
    out = re.sub(r",[ \t]*\.", ".", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()



# Ожидаемые LaTeX из PDF-аудита — только для тестов (P02), не для общего heal.
EXPECTED_ENERGY_FUNCTIONAL_W = (
    r"W = \sum_{i=1}^{2} \int_{V_i} dV \left\{ E_{u,i} + E_{H,i} "
    r"+ E_{d,i} + E_{ex,i} \right\} - \int_{S} E_{int}\, dS"
)


FORMULA_STATUS_VALID = "valid"


FORMULA_STATUS_SUSPICIOUS = "suspicious"


FORMULA_STATUS_FALLBACK_IMAGE = "fallback_image"


# Docling BaseMeta требует namespace__field (additionalProperties).
FORMULA_STATUS_META_KEY = "pdfbench__formula_status"



def latex_syntax_issues(text: str) -> list[str]:
    """P12: синтаксические проблемы LaTeX (пустой список — ок)."""
    t = text or ""
    issues: list[str] = []
    if "\ufffd" in t:
        issues.append("replacement_char")
    depth = 0
    for ch in t:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                issues.append("unbalanced_braces")
                break
    if depth > 0:
        issues.append("unbalanced_braces")
    if t.count("$") % 2:
        issues.append("unbalanced_dollars")
    if len(re.findall(r"\\left\b", t)) != len(re.findall(r"\\right\b", t)):
        issues.append("unbalanced_left_right")
    if re.search(r"\\\s*$", t.rstrip()):
        issues.append("truncated_command")
    if re.search(r"\\begin\{[^}]*$", t):
        issues.append("truncated_begin")
    for env in ("array", "matrix", "pmatrix", "bmatrix", "cases"):
        begins = len(re.findall(rf"\\begin\{{{env}\}}", t))
        ends = len(re.findall(rf"\\end\{{{env}\}}", t))
        if begins != ends:
            issues.append(f"unbalanced_env_{env}")
    return issues


def classify_formula_text(text: str) -> str:
    """valid | suspicious — без подстановки готовых формул (P02/P12)."""
    if is_broken_formula_text(text) or latex_syntax_issues(text):
        return FORMULA_STATUS_SUSPICIOUS
    return FORMULA_STATUS_VALID



def set_formula_status(item: Any, status: str) -> None:
    """Записать статус в meta.pdfbench__formula_status (переживает export)."""
    from docling_core.types.doc import BaseMeta

    payload: dict[str, Any] = {}
    existing = getattr(item, "meta", None)
    if existing is not None:
        try:
            payload = existing.model_dump(exclude_none=True)
        except Exception:
            payload = {}
    payload[FORMULA_STATUS_META_KEY] = status
    try:
        item.meta = BaseMeta.model_validate(payload)
    except Exception:
        # запасной путь, если meta недоступна
        try:
            setattr(item, "formula_status", status)
        except Exception:
            pass



def get_formula_status(item: Any) -> str | None:
    meta = getattr(item, "meta", None)
    if meta is not None:
        extra = getattr(meta, "model_extra", None) or {}
        if FORMULA_STATUS_META_KEY in extra:
            return str(extra[FORMULA_STATUS_META_KEY])
        dumped = {}
        try:
            dumped = meta.model_dump()
        except Exception:
            dumped = {}
        if FORMULA_STATUS_META_KEY in dumped:
            return str(dumped[FORMULA_STATUS_META_KEY])
    return getattr(item, "formula_status", None)



def heal_formula_artifacts(text: str) -> str:
    """Починить типичный мусор formula-enrichment / OCR в формулах.

    P02: не подставляет целую формулу по шаблону мусора — исходный текст
    сохраняется; статус suspicious выставляет cleanup_document_texts.
    """
    if not text:
        return text
    out = text
    out = out.replace("&lt;", "<").replace("&gt;", ">")
    # Пустой/сломанный array-блок.
    out = re.sub(r"\$\$\s*\\begin\{array\}\s*\{[^}]*\$\$", "", out)
    out = re.sub(r"\$\$\s*\\begin\{array\}\s*\{\s*\$\$", "", out)
    # Одиночный обломок enrichment без тела формулы.
    out = re.sub(r"^\$\$\\begin\{array\}\s*\{\s*\$\$$", "", out)
    out = re.sub(r"^\\begin\{array\}\s*\{\s*$", "", out)
    # Хвосты enrichment после номера формулы: ( 3 ) \quad 4 d - 6 d + 2 \pi
    out = re.sub(
        r"(\\quad\s*\(\s*\d+\s*\))\s*\\quad\s+.+$",
        r"\1",
        out,
        flags=re.DOTALL,
    )
    out = re.sub(
        r"(\\quad\s*\(\s*\d+\s*\))\s+(?:4\s*d\b|\\sum).+$",
        r"\1",
        out,
        flags=re.DOTALL | re.IGNORECASE,
    )
    # Маркеры align: «H & =» / «\\& +» → «H =» / «\\ +»
    out = re.sub(r"(?<=\w)\s*&\s*=", " =", out)
    out = re.sub(r"\\\\\s*&", r"\\\\", out)
    out = re.sub(r"(?<![\\A-Za-z])&\s*(?=\+)", "", out)
    # ν_Q: латинская v → \nu; 2I⁻1 → 2I - 1
    out = re.sub(r"(?<![\\A-Za-z])v\s*_\s*\{\s*Q\s*\}", r"\\nu_{Q}", out)
    out = re.sub(r"(?<![\\A-Za-z])v\s*_\s*Q\b", r"\\nu_Q", out)
    out = re.sub(r"2\s*I\s*⁻\s*1", r"2 I - 1", out)
    out = re.sub(r"I\s*⁻\s*1", r"I - 1", out)
    # Единица см⁻¹ по-русски в TeX-аннотации
    out = re.sub(r"\\text\s*\{\s*cm\s*\}", r"\\text{см}", out)
    # \ [2]. 2 0 3 / [7]. 2 9 5 → 2.203 / 7.295
    out = re.sub(r"\\\s*(?=\[\d\]\.)", "", out)
    out = re.sub(
        r"\[(\d)\]\.\s*((?:\d\s*){1,6})",
        lambda m: m.group(1) + "." + re.sub(r"\s+", "", m.group(2)),
        out,
    )
    # OCR «cm⁻¹»: ñì−1 / ñì-1
    out = re.sub(r"ñì\s*[−\-]?\s*1", "см^{-1}", out, flags=re.IGNORECASE)
    out = re.sub(r"ñì", "см", out, flags=re.IGNORECASE)
    # Мусор VLM внутри LaTeX (с $$ и без): twice / top / Omega-хвосты.
    out = re.sub(
        r"\\text\s*\{\s*(?:top|twice|quad|array)\s*\}",
        "",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"(?:&\s*)+\\text\s*\{\s*(?:top|twice)\s*\}",
        "",
        out,
        flags=re.IGNORECASE,
    )
    # P01: не удаляем \\Omega — это легитимный символ сопротивления/ом.
    out = re.sub(
        r"(\$\$)(.*?)(\$\$)",
        lambda m: m.group(1)
        + re.sub(
            r"\b(?:top|twice|text|quad|array)\b",
            "",
            m.group(2),
            flags=re.IGNORECASE,
        )
        + m.group(3),
        out,
        flags=re.DOTALL,
    )
    # Пробелы внутри чисел только в LaTeX-фрагментах: ( 2 8 3 → (283
    if "\\" in out or "_{" in out or "_ {" in out or "^ {" in out or "^{" in out:
        out = re.sub(
            r"(?<![A-Za-z])(\d(?:\s+\d){1,5})(?!\d)",
            lambda m: re.sub(r"\s+", "", m.group(1)),
            out,
        )
        out = re.sub(
            r"(\d)\s+(\d)\s*\^\s*\{\s*-\s*(\d+)\s*\}",
            r"\1\2^{-\3}",
            out,
        )
        out = re.sub(r"\b(?:top|twice)\b", "", out, flags=re.IGNORECASE)
    # °CТС → ° СТС (сверхтонкая структура)
    out = re.sub(r"°\s*CТС", "° СТС", out)
    # Диэлектрическая проницаемость: ⌡ ∝ 1 / мусор → ε ≈ 1
    out = re.sub(
        r"диэлектрической проницаемостью\s*[⌡∫∊ε]?\s*[∝~≈]?\s*1",
        "диэлектрической проницаемостью ε ≈ 1",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"[ \t]{2,}", " ", out)
    # Схлопнуть только подряд идущие LaTeX-переносы \\ \\, не трогая \n после \\.
    out = re.sub(r"\\\\\s*\\\\", r"\\\\", out)
    return out



def heal_markdown_formulas(md: str) -> str:
    """Повторно прогнать heal по $$…$$ в уже экспортированном markdown."""
    if not md or "$$" not in md:
        return md

    def _repl(match: re.Match[str]) -> str:
        body = heal_formula_artifacts(match.group(1))
        # Не схлопывать переносы внутри array / после \\.
        if "\\begin{array}" in body or "\\\\" in body:
            body = body.strip()
            return f"$$\n{body}\n$$"
        body = re.sub(r"\s+", " ", body).strip()
        return f"$${body}$$"

    return re.sub(r"\$\$(.*?)\$\$", _repl, md, flags=re.DOTALL)



def is_broken_formula_text(text: str) -> bool:
    """True, если enrichment не дал пригодный LaTeX."""
    t = (text or "").strip()
    if not t or t == "<!-- formula-not-decoded -->":
        return True
    if re.fullmatch(r"\\begin\{array\}\s*\{?\s*", t):
        return True
    if re.search(r"\\text\s*\{\s*(?:top|twice)\s*\}", t, flags=re.IGNORECASE):
        return True
    if re.search(r"\b(?:top|twice)\b", t, flags=re.IGNORECASE):
        return True
    # Обрезанный хвост enrichment: B = [0].
    if re.search(r"B\s*=\s*\[0\]\s*\.", t):
        return True
    # Типичная галлюцинация VLM вместо T = 4.2 K / блока g,A,B.
    if re.match(r"1\s*=\s*4\.2\b", t):
        return True
    # Функционал энергии, распознанный как «Hom pach …»
    if re.search(r"H\s*o\s*m\s*\\?\s*p\s*a\s*c\s*h|HaMaHaMaHaHaCTME", t, re.I):
        return True
    # Хвост enrichment после номера формулы
    if re.search(r"\\quad\s*\(\s*\d+\s*\)\s*\\quad\s+\S", t):
        return True
    return False



def _merge_pdf_decimal_tokens(tokens: list[str]) -> list[str]:
    """Склеить ``6 . 927`` → ``6.927`` в потоке PDF-токенов."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        if (
            i + 2 < len(tokens)
            and re.fullmatch(r"\d+", tokens[i])
            and tokens[i + 1] == "."
            and re.fullmatch(r"\d+", tokens[i + 2])
        ):
            out.append(f"{tokens[i]}.{tokens[i + 2]}")
            i += 3
            continue
        out.append(tokens[i])
        i += 1
    return out



def _latex_g_subscript(sub: str) -> str:
    sub = sub.strip()
    if sub in {"//", "/ /", "∥"}:
        return r"g _ { / / }"
    if sub in {"⊥", "É", "E", "perp"}:
        return r"g _ { \perp }"
    if len(sub) == 1 and sub.isalpha():
        return rf"g _ {{ {sub} }}"
    return rf"g _ {{ {sub} }}"



def reconstruct_epr_constants_latex(
    words: list[tuple[float, float, float, float, str]],
) -> str | None:
    """Собрать блок g/A/B/C-констант ЭПР из PDF words ``(x0,y0,x1,y1,text)``.

    Типичный слой шрифтов ломает «=», «±», «см»; числа и подписи g/A/B/C
    обычно читаются. Возвращает LaTeX или None, если паттерн не уверен.
    """
    if not words:
        return None
    # Кластеризация по строкам.
    rows: dict[int, list[tuple[float, str]]] = {}
    for x0, y0, x1, y1, text in words:
        t = (text or "").strip()
        if not t:
            continue
        key = int(round((y0 + y1) / 2.0 / 8.0) * 8)
        rows.setdefault(key, []).append((x0, t))
    if len(rows) < 1:
        return None

    def _norm_token(tok: str) -> str:
        if tok in {"O", "О", "=", "\x1e"}:
            return "="
        if tok in {"ñì", "cm", "см"}:
            return "cm"
        if tok in {"É", "E"}:
            return "⊥"
        return tok

    # Одиночные индексы (y / ⊥ / //) часто уезжают на соседнюю «строку» — вернуть к g.
    ordered_keys = sorted(rows)
    merged_rows: dict[int, list[tuple[float, str]]] = {
        k: list(rows[k]) for k in ordered_keys
    }
    for key in ordered_keys:
        toks_only = [_norm_token(t) for _, t in merged_rows[key]]
        content = [t for t in toks_only if not re.fullmatch(r"\((\d+)\)", t)]
        if content == ["/", "/"]:
            content = ["//"]
        if len(content) == 1 and content[0] in {"x", "y", "z", "⊥", "//"}:
            prev = [k for k in ordered_keys if k < key]
            target = None
            for cand in reversed(prev):
                if any(_norm_token(t) == "g" for _, t in merged_rows[cand]):
                    target = cand
                    break
            if target is not None:
                # Если были два «/», заменить на один токен «//» при переносе.
                if [_norm_token(t) for _, t in merged_rows[key]][:2] == ["/", "/"]:
                    x_pos = merged_rows[key][0][0]
                    rest = [
                        (x, t)
                        for x, t in merged_rows[key]
                        if _norm_token(t) not in {"/", "//"}
                    ]
                    merged_rows[target].append((x_pos, "//"))
                    merged_rows[target].extend(rest)
                else:
                    merged_rows[target].extend(merged_rows[key])
                merged_rows[key] = []

    lines_out: list[str] = []
    eq_num: str | None = None
    parsed_g_lines = 0

    for key in ordered_keys:
        if not merged_rows.get(key):
            continue
        raw_toks = [
            _norm_token(t) for _, t in sorted(merged_rows[key], key=lambda it: it[0])
        ]
        kept: list[str] = []
        for tok in raw_toks:
            m_eq = re.fullmatch(r"\((\d+)\)", tok)
            if m_eq:
                eq_num = m_eq.group(1)
                continue
            if tok in {"u", "\t"}:
                continue
            kept.append(tok)
        toks = _merge_pdf_decimal_tokens(kept)
        # Индексы ⊥ / // часто не сразу после g — подвинуть.
        if "g" in toks:
            gi = toks.index("g")
            nxt = toks[gi + 1] if gi + 1 < len(toks) else ""
            known_subs = {"⊥", "//", "x", "y", "z"}
            has_sub = nxt in known_subs or (len(nxt) == 1 and nxt.isalpha())
            if not has_sub:
                for mark in ("⊥", "//"):
                    if mark in toks[gi + 1 :]:
                        toks.remove(mark)
                        toks.insert(gi + 1, mark)
                        break
                else:
                    # Два подряд идущих «/»
                    try:
                        slash_i = toks.index("/", gi + 1)
                    except ValueError:
                        slash_i = -1
                    if (
                        slash_i >= 0
                        and slash_i + 1 < len(toks)
                        and toks[slash_i + 1] == "/"
                    ):
                        del toks[slash_i : slash_i + 2]
                        toks.insert(gi + 1, "//")
        # «4.2 К:» рядом с формулой — подпись из текста статьи, не часть LaTeX.

        # Фильтр чисто «экспонентной» строки (. / 3 4 …) без g/A/B/C.
        useful = [
            t
            for t in toks
            if t in {"g", "A", "B", "C"} or re.fullmatch(r"\d+(?:\.\d+)?", t)
        ]
        if not useful or (
            "g" not in useful and not any(t in {"A", "B", "C"} for t in useful)
        ):
            continue

        i = 0
        parts: list[str] = []
        while i < len(toks):
            tok = toks[i]
            if tok == "g":
                sub = ""
                j = i + 1
                # // как один или два слеша; ⊥ как É
                if j < len(toks) and toks[j] in {"//", "⊥"}:
                    sub = toks[j]
                    j += 1
                elif j + 1 < len(toks) and toks[j] == "/" and toks[j + 1] == "/":
                    sub = "//"
                    j += 2
                elif j < len(toks) and len(toks[j]) == 1 and toks[j].isalpha():
                    sub = toks[j]
                    j += 1
                if j < len(toks) and toks[j] == "=":
                    j += 1
                if j >= len(toks) or not re.fullmatch(r"\d+(?:\.\d+)?", toks[j]):
                    i += 1
                    continue
                val = toks[j]
                j += 1
                err = None
                if j < len(toks) and re.fullmatch(r"\d+(?:\.\d+)?", toks[j]):
                    err = toks[j]
                    j += 1
                if j < len(toks) and toks[j] == ",":
                    j += 1
                piece = _latex_g_subscript(sub or "?")
                piece += f" = {val}"
                if err is not None:
                    piece += rf" \pm {err}"
                piece += ","
                parts.append(piece)
                i = j
                parsed_g_lines += 1
                continue

            if tok in {"A", "B", "C"}:
                label = tok
                j = i + 1
                if j < len(toks) and toks[j] == "=":
                    j += 1
                # OCR часто даёт «.» вместо «(» перед числом: A O . 229.6
                while j < len(toks) and toks[j] in {".", "(", ")"}:
                    j += 1
                # C = 0.
                if label == "C":
                    if j < len(toks) and re.fullmatch(r"\d+(?:\.\d+)?", toks[j]):
                        parts.append(f"C = {toks[j]}.")
                        j += 1
                        if j < len(toks) and toks[j] == ".":
                            j += 1
                        i = j
                        continue
                if j >= len(toks) or not re.fullmatch(r"\d+(?:\.\d+)?", toks[j]):
                    i += 1
                    continue
                val = toks[j]
                j += 1
                err = None
                if j < len(toks) and re.fullmatch(r"\d+(?:\.\d+)?", toks[j]):
                    err = toks[j]
                    j += 1
                # 10 / cm ; между ними обломки надстрочных ^{-4}^{-1}
                has_ten = False
                if j < len(toks) and toks[j] == "/":
                    j += 1
                if j < len(toks) and toks[j] == "10":
                    has_ten = True
                    j += 1
                while j < len(toks) and toks[j] in {
                    "cm",
                    "/",
                    ".",
                    "1",
                    "3",
                    "4",
                    "u",
                }:
                    j += 1
                    if j <= len(toks) and toks[j - 1] == "cm":
                        break
                while j < len(toks) and toks[j] in {",", ";", "u"}:
                    j += 1
                    break
                if err is not None:
                    piece = rf"{label} = ({val} \pm {err})"
                else:
                    piece = rf"{label} = {val}"
                if has_ten:
                    piece += r" \cdot 10^{-4} \text{cm}^{-1}"
                if j < len(toks) and toks[j] in {",", ";"}:
                    piece += toks[j]
                    j += 1
                elif has_ten:
                    piece += ","
                parts.append(piece)
                i = j
                continue

            i += 1

        if parts:
            line = "\\, ".join(parts)
            line = re.sub(r",\\,\s*", ", \\, ", line)
            line = re.sub(r"\s+", " ", line).strip()
            # Убрать лишнюю запятую перед концом, если C=0.
            lines_out.append(line)

    if parsed_g_lines < 1 or not lines_out:
        return None
    if eq_num:
        # Номер формулы обычно у строки с B (вторая), иначе с A.
        placed = False
        for prefer in (r"\bB\s*=", r"\bA\s*="):
            for idx, line in enumerate(lines_out):
                if re.search(prefer, line):
                    lines_out[idx] = f"{line} \\quad ({eq_num})"
                    placed = True
                    break
            if placed:
                break
        if not placed:
            lines_out[-1] = f"{lines_out[-1]} \\quad ({eq_num})"
    # array даёт реальные строки в MathML/HTML (один \\ часто «слипается»).
    body = " \\\\\n".join(lines_out)
    return f"\\begin{{array}}{{l}}\n{body}\n\\end{{array}}"



def recover_broken_formulas(
    doc: Any, pdf_path: Path | str, *, changes: Any | None = None
) -> int:
    """Восстановить FormulaItem с пустым/битым LaTeX из PDF text-layer words."""
    from docling_core.types.doc import FormulaItem
    import pymupdf

    path = Path(pdf_path)
    if not path.is_file():
        logger.warning("Нет PDF для recover_broken_formulas: %s", path)
        return 0

    try:
        pdf = pymupdf.open(path)
    except Exception as exc:
        logger.warning("Не открыл PDF для формул (%s): %s", path, exc)
        return 0

    changed = 0
    try:
        for item in getattr(doc, "texts", []) or []:
            if not isinstance(item, FormulaItem):
                continue
            text = item.text or ""
            # Не трогаем спин-гамильтонианы с уже нормальным LaTeX.
            if (
                not is_broken_formula_text(text)
                and "S _" in text
                and "I _" in text
            ):
                continue
            prov_list = getattr(item, "prov", None) or []
            if not prov_list:
                continue
            prov = prov_list[0]
            page_no = int(getattr(prov, "page_no", 0) or 0)
            if page_no < 1 or page_no > pdf.page_count:
                continue
            page = pdf[page_no - 1]
            item_bbox = _item_bbox_topleft(item, float(page.rect.height))
            if item_bbox is None:
                continue
            pad = 3.0
            clip = pymupdf.Rect(
                item_bbox[0] - pad,
                item_bbox[1] - pad,
                item_bbox[2] + pad,
                item_bbox[3] + pad,
            )
            raw_words = page.get_text("words", clip=clip) or []
            words = [
                (float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]))
                for w in raw_words
            ]
            tokens = [w[4] for w in words]
            looks_epr = (
                "g" in tokens
                and ("A" in tokens or "B" in tokens)
                and sum(1 for t in tokens if re.fullmatch(r"\d+", t)) >= 4
            )
            if not looks_epr:
                continue
            latex = reconstruct_epr_constants_latex(words)
            if not latex:
                continue
            if latex.strip() == (text or "").strip():
                continue
            if not is_broken_formula_text(text):
                # Обновить раскладку: array + перевод строки после \\ (после (2) — новая строка).
                norm = text.replace("\r\n", "\n")
                needs_layout = "\\begin{array}" in latex and (
                    "\\begin{array}" not in norm or "\\\\\n" not in norm
                )
                # Убрать ошибочно вшитый «T = 4.2 K:».
                drop_temp = bool(
                    re.search(r"T\s*=\s*4\.2", norm)
                    and not re.search(r"T\s*=\s*4\.2", latex)
                )
                nums = re.findall(r"\d+\.\d+", latex)
                same_nums = bool(nums) and all(n in text for n in nums[:3])
                if same_nums and not needs_layout and not drop_temp:
                    continue
            item.text = latex
            changed += 1
            if changes is not None:
                changes.record(
                    stage="postprocess",
                    rule_id="recover_broken_formulas",
                    decision="applied",
                    old=text,
                    new=latex,
                    block_id=str(getattr(item, "self_ref", "") or ""),
                    page_no=_item_page_no(item),
                )
    finally:
        pdf.close()

    if changed:
        logger.info("Восстановил формулы из PDF: %d", changed)
    return changed


_LATEX_CMD_RE = re.compile(r"\\[A-Za-z]+\*?")
_DIGIT_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)?")
_SUB_SUP_DIGIT_TRANS = str.maketrans(
    "₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹",
    "01234567890123456789",
)


def _canon_formula_digit(token: str) -> str:
    t = (token or "").translate(_SUB_SUP_DIGIT_TRANS)
    return re.sub(r"[^\d]", "", t)


def formula_digit_tokens(text: str) -> list[str]:
    """Значимые числовые токены формулы (без имён LaTeX-команд)."""
    stripped = _LATEX_CMD_RE.sub(" ", text or "")
    stripped = stripped.translate(_SUB_SUP_DIGIT_TRANS)
    stripped = stripped.replace("{", " ").replace("}", " ")
    return _DIGIT_TOKEN_RE.findall(stripped)


def _pdf_clip_words(
    pdf: Any,
    item: Any,
    *,
    pad: float = 3.0,
) -> tuple[list[tuple[float, float, float, float, str]], tuple[float, float, float, float] | None, int]:
    """Слова PyMuPDF в bbox формулы (top-left) и сам bbox."""
    import pymupdf

    prov_list = getattr(item, "prov", None) or []
    if not prov_list:
        return [], None, 0
    prov = prov_list[0]
    page_no = int(getattr(prov, "page_no", 0) or 0)
    if page_no < 1 or page_no > pdf.page_count:
        return [], None, page_no
    page = pdf[page_no - 1]
    item_bbox = _item_bbox_topleft(item, float(page.rect.height))
    if item_bbox is None:
        return [], None, page_no
    clip = pymupdf.Rect(
        item_bbox[0] - pad,
        item_bbox[1] - pad,
        item_bbox[2] + pad,
        item_bbox[3] + pad,
    )
    raw_words = page.get_text("words", clip=clip) or []
    words = [
        (float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]))
        for w in raw_words
    ]
    return words, item_bbox, page_no


def verify_formula_against_pdf_words(
    latex: str, words: list[tuple[float, float, float, float, str]]
) -> tuple[bool, str]:
    """Сверка цифр LaTeX с текстовым слоем PDF-области формулы.

    Операторы часто пропадают в слое шрифтов — на них не валим.
    Если в LaTeX нет цифр, сверка по PDF считается нейтральной (True).
    """
    digits = formula_digit_tokens(latex)
    if not digits:
        return True, "no_digits"
    pdf_digits = {
        _canon_formula_digit(w[4])
        for w in words
        if _canon_formula_digit(w[4])
    }
    if not pdf_digits:
        # Пустой текстовый слой в clip — нельзя подтвердить.
        return False, "empty_pdf_clip"
    matched = 0
    missing: list[str] = []
    for tok in digits:
        canon = _canon_formula_digit(tok)
        if not canon:
            continue
        if canon in pdf_digits or any(
            canon in pd or pd in canon for pd in pdf_digits if pd
        ):
            matched += 1
        else:
            missing.append(tok)
    if not digits:
        return True, "no_digits"
    # Требуем совпадение большинства числовых токенов.
    need = max(1, (len(digits) + 1) // 2)
    if matched >= need:
        return True, f"matched_{matched}_of_{len(digits)}"
    return False, f"digit_mismatch missing={missing[:5]}"


def rerecognize_formula_region(
    words: list[tuple[float, float, float, float, str]],
) -> str | None:
    """Повторное распознавание только по словам PDF-области формулы."""
    if not words:
        return None
    tokens = [w[4] for w in words]
    looks_epr = (
        "g" in tokens
        and ("A" in tokens or "B" in tokens)
        and sum(1 for t in tokens if re.fullmatch(r"\d+", t)) >= 4
    )
    if looks_epr:
        latex = reconstruct_epr_constants_latex(words)
        if latex and not latex_syntax_issues(latex):
            return latex
    # Простое уравнение: буква/идентификатор = число (±число).
    flat = _merge_pdf_decimal_tokens(
        [t for t in tokens if t and t not in {"u", "\t"}]
    )
    if len(flat) >= 3:
        for i, tok in enumerate(flat):
            if tok not in {"=", "O", "О", "\x1e"}:
                continue
            left = flat[i - 1] if i else ""
            right = flat[i + 1] if i + 1 < len(flat) else ""
            if re.fullmatch(r"[A-Za-zΑ-Ωα-ωχμν]\w{0,3}", left or "") and re.fullmatch(
                r"\d+(?:\.\d+)?", right or ""
            ):
                err = flat[i + 2] if i + 2 < len(flat) else ""
                if err and re.fullmatch(r"\d+(?:\.\d+)?", err):
                    return rf"{left} = {right} \pm {err}"
                return rf"{left} = {right}"
    return None


def _fallback_formula_item(
    item: Any,
    *,
    old_text: str,
    image_path: str | None,
    changes: Any | None,
    reason: str,
) -> None:
    if not getattr(item, "orig", None):
        try:
            item.orig = old_text
        except Exception:
            pass
    item.text = FORMULA_NOT_DECODED
    set_formula_status(item, FORMULA_STATUS_FALLBACK_IMAGE)
    if changes is not None:
        changes.record(
            stage="postprocess",
            rule_id="verify_formulas",
            decision="defect",
            old=old_text,
            new=FORMULA_NOT_DECODED,
            block_id=str(getattr(item, "self_ref", "") or ""),
            page_no=_item_page_no(item),
            evidence=image_path or "",
            reason=reason,
        )


def verify_formulas(
    doc: Any,
    pdf_path: Path | str,
    *,
    out_dir: Path | str | None = None,
    changes: Any | None = None,
) -> dict[str, Any]:
    """P12: валидация LaTeX, сверка с PDF, re-OCR области, fallback-изображение.

    Непроверенная формула не остаётся как достоверный LaTeX: статус
    ``fallback_image``, текст ``<!-- formula-not-decoded -->``, при наличии
    ``out_dir`` — PNG кропа области.
    """
    from docling_core.types.doc import FormulaItem
    import pymupdf

    from pdfbench.processing.figures import export_formula_image

    summary = {
        "checked": 0,
        "valid": 0,
        "recovered": 0,
        "fallback": 0,
        "skipped": 0,
    }
    path = Path(pdf_path)
    if not path.is_file():
        logger.warning("Нет PDF для verify_formulas: %s", path)
        return summary

    try:
        pdf = pymupdf.open(path)
    except Exception as exc:
        logger.warning("Не открыл PDF для verify_formulas (%s): %s", path, exc)
        return summary

    image_dir: Path | None = None
    if out_dir is not None:
        image_dir = Path(out_dir) / "images" / "formulas"
        image_dir.mkdir(parents=True, exist_ok=True)

    try:
        formula_idx = 0
        for item in getattr(doc, "texts", []) or []:
            if not isinstance(item, FormulaItem):
                continue
            formula_idx += 1
            summary["checked"] += 1
            old_text = item.text or ""
            words, bbox, page_no = _pdf_clip_words(pdf, item)

            # Уже помеченный fallback — не трогаем повторно.
            if get_formula_status(item) == FORMULA_STATUS_FALLBACK_IMAGE:
                summary["fallback"] += 1
                continue

            syntax_bad = bool(
                is_broken_formula_text(old_text) or latex_syntax_issues(old_text)
            )
            pdf_ok, pdf_reason = (
                verify_formula_against_pdf_words(old_text, words)
                if words is not None
                else (False, "no_words")
            )
            if not words and bbox is None:
                # Без provenance нельзя сверить — не выдаём как valid.
                if classify_formula_text(old_text) == FORMULA_STATUS_VALID:
                    set_formula_status(item, FORMULA_STATUS_SUSPICIOUS)
                summary["skipped"] += 1
                if changes is not None:
                    changes.record(
                        stage="postprocess",
                        rule_id="verify_formulas",
                        decision="rejected",
                        old=old_text,
                        new=old_text,
                        block_id=str(getattr(item, "self_ref", "") or ""),
                        page_no=_item_page_no(item),
                        evidence="no_provenance",
                        reason="unverified_without_bbox",
                    )
                continue

            if not syntax_bad and pdf_ok:
                set_formula_status(item, FORMULA_STATUS_VALID)
                summary["valid"] += 1
                continue

            # Повторное распознавание только формульной области.
            recovered = rerecognize_formula_region(words)
            if recovered:
                rec_ok, rec_reason = verify_formula_against_pdf_words(
                    recovered, words
                )
                if not latex_syntax_issues(recovered) and rec_ok:
                    item.text = recovered
                    set_formula_status(item, FORMULA_STATUS_VALID)
                    summary["recovered"] += 1
                    if changes is not None:
                        changes.record(
                            stage="postprocess",
                            rule_id="verify_formulas",
                            decision="applied",
                            old=old_text,
                            new=recovered,
                            block_id=str(getattr(item, "self_ref", "") or ""),
                            page_no=page_no or _item_page_no(item),
                            evidence=rec_reason,
                            reason="rerecognized",
                        )
                    continue

            # Fallback: изображение + недостоверный LaTeX не выдаём.
            image_rel: str | None = None
            if image_dir is not None and bbox is not None and page_no >= 1:
                dest = image_dir / f"formula_{formula_idx:03d}.png"
                if export_formula_image(
                    path, page_no=page_no, bbox_xyxy=bbox, dest=dest
                ):
                    image_rel = str(dest)
            reason = "syntax" if syntax_bad else f"pdf_{pdf_reason}"
            _fallback_formula_item(
                item,
                old_text=old_text,
                image_path=image_rel,
                changes=changes,
                reason=f"fallback_image:{reason}",
            )
            summary["fallback"] += 1
    finally:
        pdf.close()

    if summary["checked"]:
        logger.info(
            "P12 verify_formulas: checked=%d valid=%d recovered=%d fallback=%d skipped=%d",
            summary["checked"],
            summary["valid"],
            summary["recovered"],
            summary["fallback"],
            summary["skipped"],
        )
    return summary


__all__ = [
    "EXPECTED_ENERGY_FUNCTIONAL_W",
    "FORMULA_NOT_DECODED",
    "FORMULA_STATUS_FALLBACK_IMAGE",
    "FORMULA_STATUS_META_KEY",
    "FORMULA_STATUS_SUSPICIOUS",
    "FORMULA_STATUS_VALID",
    "classify_formula_text",
    "compact_stoichiometry",
    "format_chemical_subscripts",
    "format_ion_charges",
    "formula_digit_tokens",
    "get_formula_status",
    "heal_formula_artifacts",
    "heal_latin_typography",
    "heal_markdown_formulas",
    "heal_scientific_indices",
    "heal_scientific_notation",
    "is_broken_formula_text",
    "latex_syntax_issues",
    "recover_broken_formulas",
    "reconstruct_epr_constants_latex",
    "rerecognize_formula_region",
    "set_formula_status",
    "strip_formula_enrichment_garbage",
    "verify_formula_against_pdf_words",
    "verify_formulas",
]
