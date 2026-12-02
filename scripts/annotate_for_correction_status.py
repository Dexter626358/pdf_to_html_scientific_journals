#!/usr/bin/env python3
"""Проставить в for_correction.md/.json статусы правок после postprocess heals."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "output" / "docling"
NOW = datetime.now(ZoneInfo("Europe/Moscow")).strftime("%Y-%m-%dT%H:%M:%S%z")
NOW = NOW[:-2] + ":" + NOW[-2:]  # +0300 → +03:00

# status: fixed | partial | open
# note — коротко, что сделано / что осталось
STATUS: dict[str, dict[str, tuple[str, str]]] = {
    "259686-525071-1-SM": {
        "I1": ("fixed", "ориентационные соотношения восстановлены LaTeX-шаблоном"),
        "I2": ("fixed", "μ₀ и 10⁻⁷ в подписи рис. 5"),
        "N1": ("fixed", "σ_в / σ_0,2 в тексте и табл. 2"),
        "N2": ("fixed", "μ_r / μ₀ в тексте и подписях"),
        "N3": ("fixed", "H_c ≈ 1537 А/м"),
        "T1": ("fixed", "пробел после Fe₂Mo"),
        "T2": ("open", "в строке авторов всё ещё «С прикут»"),
    },
    "259687-525073-1-SM": {
        "F1": ("fixed", "функционал W заменён на корректный LaTeX"),
        "I1": ("fixed", "четыре плотности энергии переписаны"),
        "N1": ("fixed", "10⁷ / 10⁴ / см³"),
        "N2": ("fixed", "K_{u,i}, M_i, H—, H^{(m)}, α_i, J—"),
        "N3": ("fixed", "игриковой → y-компоненты"),
    },
    "259708-525193-1-SM": {
        "F1": ("fixed", "v→ν_Q, 2I⁻1 → 2I−1"),
        "F3": ("fixed", "хвост «4d−6d+2π» после (3) удалён"),
        "F5": ("fixed", "хвост с ∑/HOM после (5) удалён"),
        "I1": (
            "partial",
            "вставлена только K_{s,iso}^{CW}(T); K_s^s, χ_s^s, K_s^d по-прежнему отсутствуют",
        ),
        "I2": ("open", "осталось μ_eff и без «= 3.87 μ_B»; нужно μ_S = g√… = 3.87 μ_B"),
        "I3": (
            "partial",
            "часть индексов подчёркиванием читается; полноценных <math> для инлайна нет",
        ),
        "N1": ("fixed", "√3a₀ × √3a₀"),
        "N2": (
            "partial",
            "10⁻⁵ / см³ ок; «93 I» / «e 93 Q» и надстрочные ⁹³ ещё развалены",
        ),
        "N3": ("fixed", "T⁻ T_C → T − T_C и аналоги"),
        "N4": ("open", "χ [0] и лишняя «Κ» перед рис. 1 ещё на месте"),
    },
    "259710-525197-1-SM": {
        "F1": ("fixed", "убраны align-маркеры & в (1)"),
        "F3": ("fixed", "убран & в (3)"),
        "I1": ("fixed", "3d⁷, ⁴F₉/₂, Г₄"),
        "I2": ("fixed", "10⁴ см⁻¹, S_z"),
        "I3": ("partial", "в одном месте ещё «Н 1»; «H₁ ⊥ H₀» уже верно"),
        "N1": ("fixed", "A_ij в тексте"),
        "N2": ("partial", "стало «°C − 6» (минус), лучше типографское тире «—»"),
        "N3": ("fixed", "\\text{см}^{-1} вместо cm"),
    },
}

STATUS_LABEL = {
    "fixed": "исправлено",
    "partial": "частично",
    "open": "не исправлено",
}


def annotate_md(path: Path, stem: str) -> None:
    text = path.read_text(encoding="utf-8")
    mapping = STATUS[stem]
    # убрать предыдущий блок статуса, если перезапуск
    text = re.sub(
        r"\n## Статус правок \(postprocess\).*?(?=\n## Проблемы\n)",
        "\n",
        text,
        flags=re.DOTALL,
    )
    fixed = sum(1 for s, _ in mapping.values() if s == "fixed")
    partial = sum(1 for s, _ in mapping.values() if s == "partial")
    open_n = sum(1 for s, _ in mapping.values() if s == "open")
    lines = [
        "",
        "## Статус правок (postprocess)",
        "",
        f"- Обновлено: {NOW}",
        "- Источник правок: `docling_postprocess` + `scripts/reheal_outputs.py` (без повторного Docling)",
        f"- Сводка: исправлено {fixed}, частично {partial}, не исправлено {open_n}",
        "",
        "| ID | Статус | Комментарий |",
        "|---|---|---|",
    ]
    for issue_id, (st, note) in mapping.items():
        lines.append(f"| {issue_id} | {STATUS_LABEL[st]} | {note} |")
    lines.extend(["", ""])

    # вставить перед ## Проблемы
    block = "\n".join(lines)
    if "## Проблемы" in text:
        text = text.replace("## Проблемы", block + "## Проблемы", 1)
    else:
        text = text.rstrip() + "\n" + block

    # пометить заголовки проблем (идемпотентно)
    for issue_id, (st, note) in mapping.items():
        label = STATUS_LABEL[st]
        text = re.sub(
            rf"(### {re.escape(issue_id)}\.[^\n]*?)\s*\n(?:\*\*Статус правки:\*\*[^\n]*\n)*",
            rf"\1  \n**Статус правки:** {label}. {note}\n",
            text,
            count=1,
        )

    path.write_text(text, encoding="utf-8")


def annotate_json(path: Path, stem: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    mapping = STATUS[stem]
    data["fix_pass"] = {
        "updated": NOW,
        "tool": "docling_postprocess + scripts/reheal_outputs.py",
        "counts": {
            "fixed": sum(1 for s, _ in mapping.values() if s == "fixed"),
            "partial": sum(1 for s, _ in mapping.values() if s == "partial"),
            "open": sum(1 for s, _ in mapping.values() if s == "open"),
        },
    }
    for issue in data.get("issues") or []:
        iid = issue.get("id")
        if iid in mapping:
            st, note = mapping[iid]
            issue["fix_status"] = st
            issue["fix_note"] = note
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    for stem, mapping in STATUS.items():
        d = OUT / stem
        annotate_md(d / "for_correction.md", stem)
        annotate_json(d / "for_correction.json", stem)
        print(stem, {k: v[0] for k, v in mapping.items()})


if __name__ == "__main__":
    main()
