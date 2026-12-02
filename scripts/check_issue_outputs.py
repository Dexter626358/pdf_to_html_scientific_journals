#!/usr/bin/env python3
"""Проверка PDF выпуска и результатов Docling в data/output/docling.

Пример:
  .\\.venv\\Scripts\\python.exe scripts/check_issue_outputs.py
  .\\.venv\\Scripts\\python.exe scripts/check_issue_outputs.py --prefix 259
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INPUT_DIR = ROOT / "data" / "input"
OUTPUT_DIR = ROOT / "data" / "output" / "docling"

# типичный мусор formula enrichment / битые формулы
GARBAGE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("greek_union_junk", re.compile(r"[Ι∪∩∈∋]{2,}")),
    ("formula_not_decoded", re.compile(r"formula-not-decoded|<!--\s*formula", re.I)),
    ("empty_math", re.compile(r"\$\s*\$|\\\(\s*\\\)")),
    ("broken_backslash_run", re.compile(r"\\\\{3,}")),
]


def is_pdf(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(5).startswith(b"%PDF")
    except OSError:
        return False


def scan_text(path: Path) -> dict[str, int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    hits: dict[str, int] = {}
    for name, pat in GARBAGE_PATTERNS:
        n = len(pat.findall(text))
        if n:
            hits[name] = n
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка input PDF и Docling-выхода выпуска")
    parser.add_argument(
        "--prefix",
        default="",
        help="Фильтр имён PDF (например 259 для выпуска 16512)",
    )
    parser.add_argument("--input-dir", type=Path, default=INPUT_DIR)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args(argv)

    pdfs = sorted(
        p
        for p in args.input_dir.glob("*.pdf")
        if not args.prefix or p.name.startswith(args.prefix)
    )
    if not pdfs:
        print(f"Нет PDF в {args.input_dir} (prefix={args.prefix!r})", file=sys.stderr)
        return 1

    print(f"PDF в input: {len(pdfs)}")
    bad_pdf = 0
    missing_out = 0
    warn_md = 0
    ok = 0

    for pdf in pdfs:
        stem = pdf.stem
        out = args.output_dir / stem
        md = out / "result.md"
        html = out / "result.html"
        meta = out / "meta.json"

        flags: list[str] = []
        if not is_pdf(pdf):
            bad_pdf += 1
            flags.append("bad_pdf")
        if not out.is_dir():
            missing_out += 1
            flags.append("no_output_dir")
        else:
            if not md.exists():
                flags.append("no_result.md")
            if not html.exists():
                flags.append("no_result.html")
            if md.exists():
                hits = scan_text(md)
                if hits:
                    warn_md += 1
                    flags.append("md:" + ",".join(f"{k}={v}" for k, v in hits.items()))
            if meta.exists():
                try:
                    data = json.loads(meta.read_text(encoding="utf-8"))
                    status = data.get("status") or data.get("ok")
                    if status is False or status == "error":
                        flags.append(f"meta_status={status}")
                except json.JSONDecodeError:
                    flags.append("meta_json_invalid")

        if not flags:
            ok += 1
            print(f"  OK   {stem}")
        else:
            print(f"  WARN {stem}: {'; '.join(flags)}")

    print(
        f"Итого: ok={ok} warn_md={warn_md} bad_pdf={bad_pdf} "
        f"missing_out={missing_out} / total={len(pdfs)}"
    )
    if bad_pdf or missing_out:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
