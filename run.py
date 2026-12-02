r"""
Точка входа pdf-bench: готовые команды.

  cd C:\work\Projects\test_3_models_ocr\pdf-bench
  .\.venv\Scripts\python.exe run.py list
  .\.venv\Scripts\python.exe run.py              # = ACTIVE (pipeline_docling)
  .\.venv\Scripts\python.exe run.py pipeline_docling
  .\.venv\Scripts\python.exe run.py docling
  .\.venv\Scripts\python.exe run.py correct_sample

Или:
  .\pdfbench.cmd pipeline
  .\pdfbench.cmd run --engines docling
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"

# ---------------------------------------------------------------------------
# По умолчанию: пайплайн Docling без нейросети (correction.enabled=false).
# ---------------------------------------------------------------------------
ACTIVE = "pipeline_docling"

# Готовые команды: имя → argv для CLI pdfbench
# Пустой список [] — особый обработчик ниже (pipeline_*).
COMMANDS: dict[str, list[str]] = {
    # --- полный конвейер ---
    "pipeline_docling": [],  # Docling → normalize → correct(--apply) → report
    "pipeline_no_correct": [],  # то же без нейросети
    "pipeline_force": [],  # пайплайн с --force
    # --- только Docling ---
    "docling": ["run", "--engines", "docling"],
    "docling_force": ["run", "--engines", "docling", "--force"],
    "docling_limit3": ["run", "--engines", "docling", "--limit", "3", "--force"],
    # один файл
    "gusev": ["run", "--engines", "docling", "--glob", "*Gusev*", "--force"],
    "vasilyev": ["run", "--engines", "docling", "--glob", "*Vasilyev*", "--force"],
    "fmm": ["run", "--engines", "docling", "--glob", "*FMM*", "--force"],
    "277814": [
        "run",
        "--engines",
        "docling",
        "--glob",
        "*277814*",
        "--force",
    ],
    "259710": [
        "run",
        "--engines",
        "docling",
        "--glob",
        "*259710*",
        "--force",
    ],
    "259708": [
        "run",
        "--engines",
        "docling",
        "--glob",
        "*259708*",
        "--force",
    ],
    "sample": [
        "run",
        "--engines",
        "docling",
        "--glob",
        "*467780-1240381-1-SM*",
        "--force",
    ],
    # выпуск FMM 125(1) 2024 (issue/view/16512) — все PDF из data/input
    "issue_16512": ["run", "--engines", "docling"],
    "issue_16512_force": ["run", "--engines", "docling", "--force"],
    # --- постобработка ---
    "normalize_docling": ["normalize", "--engines", "docling"],
    "align_docling": ["align", "--engines", "docling"],
    "report": ["report"],
    # --- нейрокоррекция Cloud.ru ---
    "correct_all": ["correct"],
    "correct_all_apply": ["correct", "--apply"],
    "correct_sample": ["correct", "--pdf", "467780-1240381-1-SM"],
    "correct_sample_apply": [
        "correct",
        "--pdf",
        "467780-1240381-1-SM",
        "--apply",
        "--force",
    ],
}

COMMAND_HELP: dict[str, str] = {
    "pipeline_docling": "Docling → normalize → correct(--apply) → report",
    "pipeline_no_correct": "пайплайн без нейросети (--no-correct)",
    "pipeline_force": "пайплайн с --force (пересчёт + обход кэша correct)",
    "download_16512": "скачать PDF выпуска FMM 125(1)/issue 16512 → data/input",
    "download_rcsi": "скачать PDF выпуска RCSI (URL аргументом) → data/input",
    "docling": "только Docling, все PDF",
    "docling_force": "только Docling, с --force",
    "docling_limit3": "Docling, первые 3 PDF, --force",
    "gusev": "один PDF Gusev через Docling",
    "vasilyev": "один PDF Vasilyev через Docling",
    "fmm": "один PDF FMM через Docling",
    "277814": "PDF 277814 (Камчатка/Зеленин) через Docling --force → result.html",
    "259710": "PDF 259710 (Шпинель/Шаповалов) через Docling --force → result.html",
    "259708": "PDF 259708 (ЯМР CrₓNbSe₂/Смольников) через Docling --force → result.html",
    "sample": "тестовый PDF 467780… через Docling",
    "issue_16512": "Docling по всем PDF выпуска 16512 (data/input)",
    "issue_16512_force": "то же с --force",
    "normalize_docling": "blocks.json для Docling",
    "align_docling": "align Docling ↔ текстовый слой",
    "report": "summary + compare.html",
    "correct_all": "correct dry-run по всем result.json",
    "correct_all_apply": "correct --apply по всем result.json",
    "correct_sample": "correct dry-run на 467780-1240381-1-SM",
    "correct_sample_apply": "correct --apply --force на тестовой статье",
}


def _ensure_venv() -> None:
    """Перезапуск через .venv, если вызвали системным python."""
    if not VENV_PYTHON.exists():
        return
    try:
        in_venv = Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    except OSError:
        in_venv = False
    if in_venv:
        return
    import os

    os.execv(
        str(VENV_PYTHON),
        [str(VENV_PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]],
    )


def _print_list() -> None:
    print("Команды: python run.py <имя>\n")
    print(f"По умолчанию (без аргументов): {ACTIVE}\n")
    names = list(COMMANDS)
    for extra in ("download_16512", "download_rcsi"):
        if extra not in names:
            names.insert(0, extra)
    for name in names:
        help_text = COMMAND_HELP.get(name, "")
        print(f"  {name:22s}  {help_text}")


def _invoke(argv: list[str]) -> int:
    from pdfbench.cli import app

    sys.argv = ["pdfbench", *argv]
    try:
        app()
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)
    return 0


def _run_pipeline(extra: list[str] | None = None, *, flags: list[str] | None = None) -> int:
    argv = ["pipeline", *(flags or []), *(extra or [])]
    print("Конвейер: Docling → normalize → correct → report")
    print(f"→ {' '.join(argv)}")
    return _invoke(argv)


def main() -> int:
    _ensure_venv()

    args = sys.argv[1:]
    if not args or args[0] in {"-h", "--help", "help"}:
        _print_list()
        if args and args[0] in {"-h", "--help", "help"}:
            return 0
        print(f"\nЗапускаю «{ACTIVE}»…")
        args = [ACTIVE]

    name = args[0]
    if name in {"list", "ls"}:
        _print_list()
        return 0

    if name in {"download_16512", "download_rcsi"}:
        # скачать PDF выпуска RCSI в data/input
        import subprocess

        script = ROOT / "scripts" / "download_rcsi_issue.py"
        issue = (
            args[1]
            if len(args) > 1
            else "https://journals.rcsi.science/0015-3230/issue/view/16512"
        )
        cmd = [str(VENV_PYTHON if VENV_PYTHON.exists() else sys.executable), str(script), issue, *args[2:]]
        print(f"→ download RCSI issue → data/input\n  {' '.join(cmd)}")
        return int(subprocess.call(cmd))

    if name == "pipeline_docling":
        return _run_pipeline(extra=args[1:])

    if name == "pipeline_no_correct":
        return _run_pipeline(extra=args[1:], flags=["--no-correct"])

    if name == "pipeline_force":
        return _run_pipeline(extra=args[1:], flags=["--force"])

    # совместимость со старым именем
    if name == "pipeline_docling_correct":
        return _run_pipeline(extra=args[1:], flags=["--with-correct"])

    if name not in COMMANDS:
        print(f"Нет такой команды: {name}. Смотри список: python run.py list")
        return 1

    argv = COMMANDS[name]
    if not argv:
        print(f"Команда «{name}» пустая — поправь COMMANDS в run.py")
        return 1

    extra = args[1:]
    full = [*argv, *extra]
    title = COMMAND_HELP.get(name, " ".join(full))
    print(f"→ {title}")
    return _invoke(full)


if __name__ == "__main__":
    raise SystemExit(main())
