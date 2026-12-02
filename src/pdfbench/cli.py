"""CLI entrypoint for pdf-bench."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import typer

from pdfbench import __version__
from pdfbench.config import ROOT, load_config
from pdfbench.labels import engine_label

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Обработка PDF научных статей через Docling",
)


def _engine_label(name: str) -> str:
    return engine_label(name)


def _setup_logging(log_file: str | None) -> None:
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("%(message)s"))
    handlers: list[logging.Handler] = [console]
    if log_file:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(path, encoding="utf-8")
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )
        handlers.append(file_handler)
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    # чужой шум (модели, HTTP, transformers) — только предупреждения и выше
    for noisy in (
        "docling",
        "httpx",
        "httpcore",
        "urllib3",
        "transformers",
        "huggingface_hub",
        "filelock",
        "accelerate",
        "torch",
        "pypdfium2",
        "ocr_models",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _parse_engines(raw: str | None, config: dict) -> list[str]:
    """Return engine list; only ``docling`` is supported."""
    from pdfbench.engines import SUPPORTED_ENGINES

    if raw:
        engines = [e.strip() for e in raw.split(",") if e.strip()]
    else:
        engines = list(config.get("engines") or ["docling"])
    if not engines:
        engines = ["docling"]

    unsupported = [
        e
        for e in engines
        if e.strip().lower().replace("-", "_") not in SUPPORTED_ENGINES
    ]
    if unsupported:
        raise typer.BadParameter(
            "Поддерживается только Docling. "
            f"Недопустимо: {', '.join(unsupported)}. "
            f"Допустимо: {', '.join(SUPPORTED_ENGINES)}"
        )
    # Normalize names; keep unique order
    seen: set[str] = set()
    out: list[str] = []
    for e in engines:
        key = e.strip().lower().replace("-", "_")
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _engines_or_exit(raw: str | None, config: dict) -> list[str]:
    try:
        return _parse_engines(raw, config)
    except typer.BadParameter as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


@app.command()
def run(
    input: Path = typer.Option(None, "--input", help="Папка с PDF"),
    engines: str | None = typer.Option(
        None,
        "--engines",
        help="Только docling (параметр сохранён для совместимости)",
    ),
    limit: int | None = typer.Option(None, "--limit", help="Первые N файлов"),
    glob: str = typer.Option("*.pdf", "--glob", help="Фильтр имён"),
    workers: int = typer.Option(1, "--workers", help="Параллелизм (CPU)"),
    force: bool = typer.Option(False, "--force", help="Перезапуск даже если meta ok"),
    config: Path = typer.Option(
        ROOT / "config.yaml", "--config", help="Путь к config.yaml"
    ),
) -> None:
    """Прогнать PDF через Docling."""
    cfg = load_config(config)
    _setup_logging(cfg.get("paths", {}).get("log_file"))
    from pdfbench.runner import list_pdfs, run_engines

    input_dir = Path(input) if input else Path(cfg["paths"]["input_dir"])
    eng_list = _engines_or_exit(engines, cfg)
    pdfs = list_pdfs(input_dir, glob_pat=glob, limit=limit)
    if not pdfs:
        typer.echo(f"В папке нет PDF: {input_dir}")
        raise typer.Exit(code=1)
    names = ", ".join(_engine_label(e) for e in eng_list)
    n = len(pdfs)
    files_word = "файл" if n == 1 else ("файла" if 2 <= n <= 4 else "файлов")
    typer.echo(f"pdf-bench {__version__}: {n} PDF-{files_word}, движки: {names}")
    if force:
        typer.echo("Режим: пересчёт даже уже готовых результатов")
    results = run_engines(pdfs, eng_list, cfg, force=force, workers=workers)
    ok = sum(1 for _, _, r in results if r.status == "ok")
    failed = len(results) - ok
    if failed == 0:
        typer.echo(f"Готово: успешно {ok} из {len(results)}")
    else:
        typer.echo(f"Готово: успешно {ok} из {len(results)}, с ошибкой {failed}")


@app.command()
def report(
    pdf: str | None = typer.Option(
        None, "--pdf", help="Имя PDF (stem) для compare.html"
    ),
    engines: str | None = typer.Option(None, "--engines"),
    config: Path = typer.Option(ROOT / "config.yaml", "--config"),
) -> None:
    """Собрать summary.csv/md и опционально compare.html."""
    cfg = load_config(config)
    _setup_logging(cfg.get("paths", {}).get("log_file"))
    from pdfbench.report import build_compare_html, collect_rows, write_summary

    out = Path(cfg["paths"]["output_dir"])
    inp = Path(cfg["paths"]["input_dir"])
    rows = collect_rows(out, inp, align_dir=out / "_align")
    csv_path, md_path = write_summary(rows, out)
    typer.echo(f"Сводка CSV: {csv_path}")
    typer.echo(f"Сводка MD:  {md_path}")
    eng_list = _engines_or_exit(engines, cfg)
    if pdf:
        html = build_compare_html(Path(pdf).stem, inp, out, eng_list)
        typer.echo(f"Сравнение:  {html}")
    else:
        # build for first available stem that has any engine output
        stems = sorted({r["pdf"] for r in rows})
        if stems:
            html = build_compare_html(stems[0], inp, out, eng_list)
            typer.echo(f"Сравнение:  {html} (взяли первый PDF: {stems[0]})")


@app.command()
def normalize(
    engines: str | None = typer.Option(None, "--engines"),
    limit: int | None = typer.Option(None, "--limit"),
    config: Path = typer.Option(ROOT / "config.yaml", "--config"),
) -> None:
    """Построить blocks.json для уже обработанных PDF."""
    cfg = load_config(config)
    _setup_logging(cfg.get("paths", {}).get("log_file"))
    from pdfbench.normalizers import normalize_engine_output

    out = Path(cfg["paths"]["output_dir"])
    inp = Path(cfg["paths"]["input_dir"])
    eng_list = _engines_or_exit(engines, cfg)
    count = 0
    for eng in eng_list:
        eng_dir = out / eng
        if not eng_dir.exists():
            continue
        dirs = sorted(p for p in eng_dir.iterdir() if p.is_dir())
        if limit is not None:
            dirs = dirs[:limit]
        for pdf_dir in dirs:
            source = str(inp / f"{pdf_dir.name}.pdf")
            try:
                doc = normalize_engine_output(eng, pdf_dir, cfg, source_pdf=source)
                typer.echo(
                    f"{_engine_label(eng)} · {pdf_dir.name}: {len(doc.blocks)} блоков"
                )
                count += 1
            except Exception:
                logging.getLogger(__name__).exception(
                    "Не удалось нормализовать %s / %s",
                    _engine_label(eng),
                    pdf_dir.name,
                )
    typer.echo(f"Нормализация завершена: {count} результатов")


@app.command()
def align(
    pdf: str | None = typer.Option(
        None, "--pdf", help="Stem одного PDF; иначе весь набор"
    ),
    engines: str | None = typer.Option(
        None,
        "--engines",
        help="Только docling (параметр сохранён для совместимости)",
    ),
    config: Path = typer.Option(ROOT / "config.yaml", "--config"),
) -> None:
    """Сопоставить блоки Docling с текстовым слоем PDF."""
    cfg = load_config(config)
    _setup_logging(cfg.get("paths", {}).get("log_file"))
    from itertools import combinations

    from pdfbench.align import align_documents, save_align_report
    from pdfbench.schema import Document
    from pdfbench.textlayer import extract_raw_text, extract_textlayer_document

    out = Path(cfg["paths"]["output_dir"])
    inp = Path(cfg["paths"]["input_dir"])
    align_root = out / "_align"
    eng_list = _engines_or_exit(engines, cfg)
    align_cfg = cfg.get("align") or {}
    iou_thr = float(align_cfg.get("iou_threshold", 0.3))
    text_thr = float(align_cfg.get("text_similarity_threshold", 0.9))
    window = int(align_cfg.get("reading_order_window", 8))

    if pdf:
        stems = [Path(pdf).stem]
    else:
        stems = sorted(
            {
                p.name
                for eng in eng_list
                for p in (out / eng).glob("*")
                if p.is_dir() and (p / "blocks.json").exists()
            }
        )

    for stem in stems:
        docs: dict[str, Document] = {}
        for eng in eng_list:
            bp = out / eng / stem / "blocks.json"
            if bp.exists():
                docs[eng] = Document.model_validate_json(bp.read_text(encoding="utf-8"))
        pdf_path = inp / f"{stem}.pdf"
        ref_text = extract_raw_text(pdf_path) if pdf_path.exists() else ""
        if pdf_path.exists():
            docs["textlayer"] = extract_textlayer_document(pdf_path)
            (align_root / stem).mkdir(parents=True, exist_ok=True)
            docs["textlayer"].model_dump_json_file(
                align_root / stem / "textlayer_blocks.json"
            )

        pairs = list(combinations(eng_list, 2))
        for eng in eng_list:
            if eng in docs and "textlayer" in docs:
                pairs.append((eng, "textlayer"))

        for a, b in pairs:
            if a not in docs or b not in docs:
                continue
            report = align_documents(
                docs[a],
                docs[b],
                iou_threshold=iou_thr,
                text_threshold=text_thr,
                reading_order_window=window,
                reference_text=ref_text or None,
            )
            save_align_report(report, align_root)
            type_s = (
                f"{report.type_agreement:.0%}"
                if report.type_agreement is not None
                else "—"
            )
            loss_s = (
                f"{report.text_loss_a:.0%}" if report.text_loss_a is not None else "—"
            )
            typer.echo(
                f"{stem}: {_engine_label(a)} ↔ {_engine_label(b)} — "
                f"совпало {report.matched_ratio:.0%}, типы {type_s}, "
                f"потеря текста {loss_s}"
            )


def _correction_enabled(cfg: dict, *, enable_override: bool) -> bool:
    if enable_override:
        return True
    return bool((cfg.get("correction") or {}).get("enabled"))


def _run_one_correction(
    *,
    cfg: dict,
    stem: str,
    apply: bool,
    all_blocks: bool,
    force: bool,
) -> None:
    from pdfbench.correction.pricing import format_cost_line
    from pdfbench.correction.providers.cloud_ru import MissingApiKeyError
    from pdfbench.correction.service import resolve_doc_dir, run_correction

    out_root = Path(cfg["paths"]["output_dir"])
    inp_root = Path(cfg["paths"]["input_dir"])
    doc_dir = resolve_doc_dir(out_root, stem)
    if not (doc_dir / "result.json").exists():
        typer.echo(f"Нет результата Docling: {doc_dir / 'result.json'}", err=True)
        raise typer.Exit(code=1)

    mode = "apply" if apply else "dry-run"
    typer.echo(f"Коррекция {stem}: режим {mode}")
    try:
        result = run_correction(
            doc_dir,
            cfg,
            apply=apply,
            check_all=all_blocks,
            force=force,
            pdf_path=inp_root / f"{stem}.pdf",
        )
    except MissingApiKeyError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    except Exception as exc:
        logging.getLogger(__name__).exception("Сбой коррекции")
        typer.echo(f"Ошибка коррекции: {type(exc).__name__}: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    report = result.report
    typer.echo(
        f"Просмотрено блоков: {result.reviewed_blocks}; "
        f"предложено к применению: {len(report.applied)}; "
        f"отклонено: {len(report.rejected)}"
    )
    typer.echo(
        f"API: requests={report.usage.requests}, "
        f"cached={report.usage.cached_requests}, "
        f"tokens={report.usage.prompt_tokens}+{report.usage.completion_tokens}, "
        f"billed={report.usage.billed_prompt_tokens}+"
        f"{report.usage.billed_completion_tokens}"
    )
    typer.echo(format_cost_line(report.usage.cost))
    if report.usage.cost:
        typer.echo(
            "Тариф: "
            f"{report.usage.cost.get('input_per_million')} ₽/1M вход, "
            f"{report.usage.cost.get('output_per_million')} ₽/1M выход"
        )
    typer.echo(f"Отчёт: {doc_dir / 'corrections.json'}")
    typer.echo(f"Diff:   {doc_dir / 'correction-review.md'}")
    if apply:
        typer.echo(f"Corrected HTML: {doc_dir / 'result.corrected.html'}")


@app.command("correct")
def correct_cmd(
    pdf: str | None = typer.Option(
        None,
        "--pdf",
        help="Stem PDF; без флага — все папки data/output/docling/*/result.json",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Записать result.corrected.* (без флага — только dry-run)",
    ),
    all_blocks: bool = typer.Option(
        False,
        "--all",
        help="Проверять все текстовые абзацы, не только подозрительные",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Обход кэша / перезапуск",
    ),
    enable: bool = typer.Option(
        False,
        "--enable",
        help="Запустить даже если correction.enabled=false в config.yaml",
    ),
    config: Path = typer.Option(ROOT / "config.yaml", "--config"),
) -> None:
    """Нейросетевая коррекция текста Docling через Cloud.ru (dry-run по умолчанию)."""
    cfg = load_config(config)
    _setup_logging(cfg.get("paths", {}).get("log_file"))

    if not _correction_enabled(cfg, enable_override=enable):
        typer.echo(
            "Нейросетевая коррекция отключена (correction.enabled=false). "
            "Включите в config.yaml или передайте --enable."
        )
        raise typer.Exit(code=0)

    out_root = Path(cfg["paths"]["output_dir"])
    if pdf:
        stems = [Path(pdf).stem]
    else:
        eng_dir = out_root / "docling"
        if not eng_dir.exists():
            typer.echo(f"Нет папки результатов: {eng_dir}", err=True)
            raise typer.Exit(code=1)
        stems = sorted(
            p.name
            for p in eng_dir.iterdir()
            if p.is_dir() and (p / "result.json").exists()
        )
        if not stems:
            typer.echo(f"Нет result.json в {eng_dir}", err=True)
            raise typer.Exit(code=1)

    for stem in stems:
        _run_one_correction(
            cfg=cfg,
            stem=stem,
            apply=apply,
            all_blocks=all_blocks,
            force=force,
        )


@app.command("pipeline")
def pipeline_cmd(
    with_correct: bool | None = typer.Option(
        None,
        "--with-correct/--no-correct",
        help="Включить/выключить нейрокоррекцию (иначе берётся correction.enabled)",
    ),
    apply_correct: bool | None = typer.Option(
        None,
        "--apply-correct/--dry-correct",
        help="Для шага correct: --apply или dry-run (иначе correction.pipeline_apply)",
    ),
    force: bool = typer.Option(False, "--force", help="force для run и correct"),
    limit: int | None = typer.Option(None, "--limit"),
    glob: str = typer.Option("*.pdf", "--glob"),
    config: Path = typer.Option(ROOT / "config.yaml", "--config"),
) -> None:
    """Конвейер: Docling → normalize → [correct?] → report."""
    cfg = load_config(config)
    _setup_logging(cfg.get("paths", {}).get("log_file"))
    corr_cfg = cfg.get("correction") or {}
    do_correct = (
        bool(corr_cfg.get("enabled")) if with_correct is None else bool(with_correct)
    )
    do_apply = (
        bool(corr_cfg.get("pipeline_apply"))
        if apply_correct is None
        else bool(apply_correct)
    )

    from pdfbench.runner import list_pdfs, run_engines

    input_dir = Path(cfg["paths"]["input_dir"])
    pdfs = list_pdfs(input_dir, glob_pat=glob, limit=limit)
    if not pdfs:
        typer.echo(f"В папке нет PDF: {input_dir}", err=True)
        raise typer.Exit(code=1)

    typer.echo(
        f"Пайплайн: Docling → normalize"
        f"{' → correct' if do_correct else ' (без correct)'}"
        " → report"
    )
    run_engines(pdfs, ["docling"], cfg, force=force, workers=1)

    # normalize
    from pdfbench.normalizers import normalize_engine_output

    out = Path(cfg["paths"]["output_dir"])
    eng_dir = out / "docling"
    if eng_dir.exists():
        for pdf_dir in sorted(p for p in eng_dir.iterdir() if p.is_dir()):
            source = str(input_dir / f"{pdf_dir.name}.pdf")
            try:
                doc = normalize_engine_output("docling", pdf_dir, cfg, source_pdf=source)
                typer.echo(f"normalize · {pdf_dir.name}: {len(doc.blocks)} блоков")
            except Exception:
                logging.getLogger(__name__).exception(
                    "Не удалось нормализовать %s", pdf_dir.name
                )

    if do_correct:
        if not _correction_enabled(cfg, enable_override=True):
            pass  # explicit --with-correct already forces
        stems = sorted(
            p.name
            for p in eng_dir.iterdir()
            if p.is_dir() and (p / "result.json").exists()
        ) if eng_dir.exists() else []
        for stem in stems:
            _run_one_correction(
                cfg=cfg,
                stem=stem,
                apply=do_apply,
                all_blocks=False,
                force=force,
            )
    else:
        typer.echo("Шаг correct пропущен (correction.enabled=false или --no-correct)")

    # report
    from pdfbench.report import build_compare_html, collect_rows, write_summary

    rows = collect_rows(out, input_dir, align_dir=out / "_align")
    csv_path, md_path = write_summary(rows, out)
    typer.echo(f"Сводка CSV: {csv_path}")
    typer.echo(f"Сводка MD:  {md_path}")
    stems = sorted({r["pdf"] for r in rows})
    if stems:
        html = build_compare_html(stems[0], input_dir, out, ["docling"])
        typer.echo(f"Сравнение:  {html}")


if __name__ == "__main__":
    app()
