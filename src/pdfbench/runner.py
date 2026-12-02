"""Batch runner for PDF engines."""

from __future__ import annotations

import logging
import signal
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from pdfbench.engines import get_engine_factory
from pdfbench.engines.base import Engine, Result
from pdfbench.labels import engine_label
from pdfbench.manifest import STAGE_POSTPROCESS, decide_local_reuse

logger = logging.getLogger(__name__)


def _label(engine: str) -> str:
    return engine_label(engine)


class TimeoutError_(TimeoutError):
    pass


def _timeout_handler(signum: int, frame: Any) -> None:
    raise TimeoutError_("engine convert timed out")


def list_pdfs(
    input_dir: Path, glob_pat: str = "*.pdf", limit: int | None = None
) -> list[Path]:
    files = sorted(input_dir.glob(glob_pat))
    if limit is not None:
        files = files[:limit]
    return files


def already_ok(
    out_dir: Path,
    *,
    pdf_path: Path | None = None,
    config: dict[str, Any] | None = None,
) -> bool:
    """True только если meta=ok и (при наличии pdf/config) отпечатки P08 совпадают.

    Без ``manifest.json`` или при смене PDF/правил — False (reuse запрещён).
    """
    meta = out_dir / "meta.json"
    if not meta.exists():
        return False
    try:
        import json

        data = json.loads(meta.read_text(encoding="utf-8"))
        if data.get("status") != "ok":
            return False
    except Exception:
        return False

    if pdf_path is None or config is None:
        from pdfbench.manifest import load_manifest

        return load_manifest(out_dir) is not None

    decision = decide_local_reuse(out_dir, pdf_path, config)
    if not decision.can_skip_local:
        logger.info(
            "P08: пересборка (%s → %s)",
            decision.reason,
            decision.rebuild_from or "full",
        )
        return False
    return True


def out_dir_for(output_root: Path, engine: str, pdf: Path) -> Path:
    return output_root / engine / pdf.stem


def _run_one(
    engine: Engine,
    pdf: Path,
    out_dir: Path,
    timeout: int | None,
) -> Result:
    if timeout and hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM, _timeout_handler)
        signal.alarm(timeout)
        try:
            return engine.timed_convert(pdf, out_dir)
        finally:
            signal.alarm(0)
    # Windows: no SIGALRM — soft timeout not enforced; rely on engine timeouts
    return engine.timed_convert(pdf, out_dir)


def _timed_rebuild_from_raw(engine: Engine, pdf: Path, out_dir: Path) -> Result:
    """Пересборка postprocess из raw без Docling convert."""
    rebuild = getattr(engine, "rebuild_from_raw", None)
    if rebuild is None:
        raise TypeError(f"{type(engine).__name__} не поддерживает rebuild_from_raw")
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    try:
        result = rebuild(pdf, out_dir)
        if result.elapsed_sec <= 0:
            result.elapsed_sec = time.perf_counter() - t0
        result.write_meta(out_dir)
        return result
    except Exception as exc:
        elapsed = time.perf_counter() - t0
        result = Result(
            status="error",
            elapsed_sec=elapsed,
            error=f"{type(exc).__name__}: {exc}",
        )
        result.write_meta(out_dir)
        return result


def run_engines(
    pdfs: list[Path],
    engine_names: list[str],
    config: dict[str, Any],
    *,
    force: bool = False,
    workers: int = 1,
) -> list[tuple[str, Path, Result]]:
    output_root = Path(config["paths"]["output_dir"])
    timeout = int(config.get("timeout_seconds") or 0) or None
    results: list[tuple[str, Path, Result]] = []

    for eng_name in engine_names:
        factory = get_engine_factory(eng_name)
        engine = factory(config)
        use_workers = workers

        logger.info("Загружаю %s…", _label(eng_name))
        engine.ensure_loaded()

        def _job(
            pdf: Path, eng: Engine = engine, name: str = eng_name
        ) -> tuple[str, Path, Result]:
            od = out_dir_for(output_root, name, pdf)
            title = _label(name)
            decision = None
            if not force:
                decision = decide_local_reuse(od, pdf, config)
                if decision.can_skip_local and already_ok(
                    od, pdf_path=pdf, config=config
                ):
                    logger.info("Пропуск (уже готово): %s · %s", title, pdf.name)
                    import json

                    meta = json.loads((od / "meta.json").read_text(encoding="utf-8"))
                    res = Result(
                        status="ok",
                        elapsed_sec=float(meta.get("elapsed_sec") or 0),
                        files=meta.get("files") or {},
                        page_count=meta.get("page_count"),
                        device=meta.get("device"),
                        engine_version=meta.get("engine_version"),
                    )
                    return name, pdf, res
                if (
                    decision.reuse_convert
                    and decision.rebuild_from == STAGE_POSTPROCESS
                    and hasattr(eng, "rebuild_from_raw")
                ):
                    logger.info(
                        "P08: postprocess из raw (%s) · %s · %s",
                        decision.reason,
                        title,
                        pdf.name,
                    )
                    res = _timed_rebuild_from_raw(eng, pdf, od)
                    if res.status == "ok":
                        logger.info(
                            "Готово (reheal) %s · %s за %.1f с",
                            title,
                            pdf.name,
                            res.elapsed_sec,
                        )
                    else:
                        logger.info(
                            "Ошибка reheal %s · %s (%s) — полный convert",
                            title,
                            pdf.name,
                            res.error,
                        )
                        res = _run_one(eng, pdf, od, timeout)
                    return name, pdf, res

            logger.info("Обрабатываю %s · %s…", title, pdf.name)
            res = _run_one(eng, pdf, od, timeout)
            if res.status == "ok":
                logger.info(
                    "Готово %s · %s за %.1f с", title, pdf.name, res.elapsed_sec
                )
            else:
                logger.info(
                    "Ошибка %s · %s (%s) за %.1f с",
                    title,
                    pdf.name,
                    res.status,
                    res.elapsed_sec,
                )
            return name, pdf, res

        if use_workers <= 1:
            for pdf in pdfs:
                results.append(_job(pdf))
        else:
            with ThreadPoolExecutor(max_workers=use_workers) as pool:
                futs = [pool.submit(_job, pdf) for pdf in pdfs]
                for fut in as_completed(futs):
                    try:
                        results.append(fut.result())
                    except Exception:
                        logger.exception("Сбой в воркере")

    return results
