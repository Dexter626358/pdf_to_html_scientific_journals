#!/usr/bin/env python3
"""Собрать platform_check.json рядом с .md и сводку метрик в pdf_audit/reports/.

Также дописать в platform_check.md блок статуса правок формул из for_correction.json
(если там есть fix_status).
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DOCLING = ROOT / "data" / "output" / "docling"
REPORTS = ROOT / "pdf_audit" / "reports"
NOW = datetime.now(ZoneInfo("Europe/Moscow")).isoformat(timespec="seconds")

STATUS_LABEL = {
    "fixed": "исправлено",
    "partial": "частично",
    "open": "не исправлено",
}


def parse_platform_md(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    stem = path.parent.name
    src_m = re.search(r"Источник:\s*(\S+)", text)
    text_ok = bool(re.search(r"\*\*Текст:\s*соответствует оригиналу\*\*", text, re.I))
    formula_m = re.search(
        r"\*\*Формулы:\s*(.*?)\*\*",
        text,
        re.I | re.DOTALL,
    )
    metrics: dict[str, object] = {}
    for label, key in [
        ("Лексическое покрытие (содержание)", "lexical_coverage_pct"),
        ("Дословность прозы (5-граммы)", "prose_5gram_pct"),
        ("Покрытие с формульными фрагментами", "coverage_with_formulas_pct"),
        ("Слов на платформе / в docling", "words_platform_docling"),
        ("Абзацев прозы", "prose_paragraphs"),
    ]:
        m = re.search(rf"\|\s*{re.escape(label)}\s*\|\s*([^|]+)\|", text)
        if not m:
            continue
        raw = m.group(1).strip()
        if key.endswith("_pct"):
            metrics[key] = float(raw.replace("%", "").replace(",", "."))
        elif key == "words_platform_docling":
            parts = [p.strip() for p in raw.split("/")]
            metrics["words_platform"] = int(parts[0]) if parts else None
            metrics["words_docling"] = int(parts[1]) if len(parts) > 1 else None
        else:
            metrics[key] = int(raw)

    structure: dict[str, dict[str, int | None]] = {}
    for label, key in [
        ("Таблицы", "tables"),
        ("Рисунки (изображения)", "figures"),
        ("Источники в списке литературы", "references"),
    ]:
        m = re.search(
            rf"\|\s*{re.escape(label)}\s*\|\s*([^|]+)\|\s*([^|]+)\|",
            text,
        )
        if m:
            structure[key] = {
                "platform": int(m.group(1).strip()),
                "docling": int(m.group(2).strip()),
            }

    return {
        "doc": stem,
        "source": src_m.group(1) if src_m else None,
        "text_matches_platform": text_ok,
        "formulas_summary": formula_m.group(1).strip() if formula_m else None,
        "metrics": metrics,
        "structure": structure,
        "generated_by": "DSH/pdf-audit/platform compare",
        "synced_at": NOW,
    }


def formula_fix_summary(stem: str) -> dict | None:
    path = DOCLING / stem / "for_correction.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("fix_pass"):
        return data["fix_pass"]
    issues = data.get("issues") or []
    counts = {"fixed": 0, "partial": 0, "open": 0}
    items = []
    for issue in issues:
        st = issue.get("fix_status")
        if not st:
            continue
        counts[st] = counts.get(st, 0) + 1
        items.append(
            {
                "id": issue.get("id"),
                "fix_status": st,
                "fix_note": issue.get("fix_note"),
                "title": issue.get("title"),
            }
        )
    if not items:
        return None
    return {
        "updated": NOW,
        "tool": "docling_postprocess + for_correction annotation",
        "counts": counts,
        "issues": items,
    }


def update_platform_md(path: Path, fix: dict | None) -> None:
    text = path.read_text(encoding="utf-8")
    text = re.sub(
        r"\n## Статус правок формул \(postprocess\).*?(?=\n## |\n<!--|\Z)",
        "\n",
        text,
        flags=re.DOTALL,
    )
    if not fix:
        path.write_text(text.rstrip() + "\n", encoding="utf-8")
        return
    counts = fix.get("counts") or {}
    lines = [
        "",
        "## Статус правок формул (postprocess)",
        "",
        f"- Обновлено: {fix.get('updated', NOW)}",
        f"- Детали по пунктам: `for_correction.md` / `for_correction.json`",
        (
            f"- Сводка: исправлено {counts.get('fixed', 0)}, "
            f"частично {counts.get('partial', 0)}, "
            f"не исправлено {counts.get('open', 0)}"
        ),
        "",
    ]
    issues = fix.get("issues")
    if issues:
        lines += [
            "| ID | Статус | Комментарий |",
            "|---|---|---|",
        ]
        for it in issues:
            st = STATUS_LABEL.get(it.get("fix_status", ""), it.get("fix_status"))
            lines.append(
                f"| {it.get('id')} | {st} | {it.get('fix_note') or ''} |"
            )
        lines.append("")
    # вставить перед «## Как считалось» или в конец перед комментарием
    block = "\n".join(lines)
    if "## Как считалось" in text:
        text = text.replace("## Как считалось", block + "## Как считалось", 1)
    else:
        text = text.rstrip() + "\n" + block
    path.write_text(text, encoding="utf-8")


def main() -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []

    for md_path in sorted(DOCLING.glob("*/platform_check.md")):
        stem = md_path.parent.name
        data = parse_platform_md(md_path)
        fix = formula_fix_summary(stem)
        if fix:
            # для md-таблицы нужен список issues
            if "issues" not in fix:
                fc = json.loads(
                    (DOCLING / stem / "for_correction.json").read_text(encoding="utf-8")
                )
                fix = {
                    **fix,
                    "issues": [
                        {
                            "id": i.get("id"),
                            "fix_status": i.get("fix_status"),
                            "fix_note": i.get("fix_note"),
                            "title": i.get("title"),
                        }
                        for i in (fc.get("issues") or [])
                        if i.get("fix_status")
                    ],
                }
            data["formula_fix"] = {
                "updated": fix.get("updated"),
                "tool": fix.get("tool"),
                "counts": fix.get("counts"),
            }
        json_path = md_path.with_suffix(".json")
        json_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        update_platform_md(md_path, fix)
        rows.append(data)
        print(f"OK  {stem} → platform_check.json")

    # сводка
    summary = {
        "updated": NOW,
        "docs": len(rows),
        "items": rows,
    }
    (REPORTS / "platform_check_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    md_lines = [
        "# Сводка platform_check",
        "",
        f"Обновлено: {NOW}",
        "",
        "Источник по статьям: `data/output/docling/<stem>/platform_check.md|.json`.",
        "Статус правок формул — из `for_correction.json` (если есть).",
        "",
        "| Документ | Текст=платформа | Лекс.% | 5-грамм% | Формулы (аудит) | Fix F/P/O |",
        "|---|---|---:|---:|---|---|",
    ]
    for row in rows:
        m = row.get("metrics") or {}
        fix = row.get("formula_fix") or {}
        counts = fix.get("counts") or {}
        fp = (
            f"{counts.get('fixed', 0)}/{counts.get('partial', 0)}/{counts.get('open', 0)}"
            if fix
            else "—"
        )
        md_lines.append(
            "| {doc} | {ok} | {lex:.2f} | {g5:.2f} | {form} | {fp} |".format(
                doc=row["doc"],
                ok="да" if row.get("text_matches_platform") else "нет",
                lex=float(m.get("lexical_coverage_pct") or 0),
                g5=float(m.get("prose_5gram_pct") or 0),
                form=(row.get("formulas_summary") or "—").replace("|", "/"),
                fp=fp,
            )
        )
    md_lines += [
        "",
        "## Расшифровка Fix F/P/O",
        "",
        "исправлено / частично / не исправлено — пункты `for_correction`.",
        "",
    ]
    (REPORTS / "platform_check_summary.md").write_text(
        "\n".join(md_lines), encoding="utf-8"
    )
    print(f"Сводка → {REPORTS / 'platform_check_summary.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
