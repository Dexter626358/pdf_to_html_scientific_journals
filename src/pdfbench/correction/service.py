"""Neural correction pipeline over Docling result.json."""

from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfbench.audit import ChangeLog, record_correction_report
from pdfbench.correction.cache import CorrectionCache, make_cache_key
from pdfbench.correction.detector import is_eligible_text_block, looks_suspicious
from pdfbench.correction.pricing import estimate_cost, format_cost_line
from pdfbench.correction.prompts import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_user_payload,
)
from pdfbench.correction.providers import CorrectionProvider, get_provider
from pdfbench.correction.providers.cloud_ru import MissingApiKeyError
from pdfbench.correction.schemas import (
    ContextBlock,
    Correction,
    CorrectionRecord,
    CorrectionsReport,
    ParagraphReview,
    ReviewRequest,
)
from pdfbench.correction.validators import (
    reclassify_whitespace_category,
    validate_correction,
)
from pdfbench.engines.docling_postprocess import (
    _html_body_fragment,
    _is_literature_header,
    bold_figure_captions_in_markdown,
    cleanup_document_texts,
    extract_inline_artifacts,
    merge_broken_paragraphs,
    number_images_in_text,
    promote_meta_identifiers,
    strip_images_keep_captions,
    unglue_dropcaps_geometric,
)

logger = logging.getLogger(__name__)

AUTO_CATEGORIES = {"missing_space", "false_space", "hyphenation"}


@dataclass
class CorrectionRunResult:
    report: CorrectionsReport
    out_dir: Path
    applied_count: int
    reviewed_blocks: int


def load_docling_document(result_json: Path) -> Any:
    from docling_core.types.doc import DoclingDocument

    return DoclingDocument.model_validate_json(
        result_json.read_text(encoding="utf-8")
    )


def _item_id(item: Any) -> str:
    ref = getattr(item, "self_ref", None)
    if ref:
        return str(ref)
    return f"text:{id(item)}"


def _iter_eligible(doc: Any) -> list[Any]:
    items: list[Any] = []
    for item, _level in doc.iterate_items():
        text = (getattr(item, "text", None) or "").strip()
        # P03: раздел литературы целиком вне нейрокоррекции.
        if _is_literature_header(text):
            break
        if is_eligible_text_block(item):
            items.append(item)
    return items


def _textlayer_blob(pdf_path: Path | None) -> str:
    if not pdf_path or not pdf_path.exists():
        return ""
    try:
        from pdfbench.textlayer import extract_raw_text

        return extract_raw_text(pdf_path)
    except Exception:
        logger.warning("Не удалось прочитать текстовый слой PDF")
        return ""


def _compact_textlayer(text: str) -> str:
    """Схлопнуть пробелы; убрать только переносы строки, не значимые дефисы.

    P04: значимый дефис («науч-ный») должен отличаться от переноса
    («науч-\\nный»), иначе вставку дефиса можно «подтвердить» текстом без него.
    """
    out = text or ""
    out = re.sub(r"[\u00ad\u2010\u2011]\s*", "", out)  # мягкие/типографские переносы
    out = re.sub(r"(?<=\w)-\s*\n\s*", "", out)  # перенос строки: «науч-\nный»
    return re.sub(r"\s+", "", out)


def minimal_change_span(old: str, new: str) -> tuple[str, str, str]:
    """P04: вернуть (общий префикс, изменённый фрагмент new, общий суффикс)."""
    limit = min(len(old), len(new))
    prefix_len = 0
    while prefix_len < limit and old[prefix_len] == new[prefix_len]:
        prefix_len += 1
    suffix_len = 0
    while (
        suffix_len < limit - prefix_len
        and old[len(old) - 1 - suffix_len] == new[len(new) - 1 - suffix_len]
    ):
        suffix_len += 1
    prefix = new[:prefix_len]
    middle = new[prefix_len : len(new) - suffix_len]
    suffix = new[len(new) - suffix_len :] if suffix_len else ""
    return prefix, middle, suffix


def _textlayer_confirms(
    old: str, new: str, blob: str, *, context_chars: int = 24
) -> bool | None:
    """P04: подтверждать только изменённый фрагмент с контекстом слева/справа.

    Раньше сверялись первые 40 символов нового текста, поэтому изменение в конце
    длинного абзаца «подтверждалось» его неизменённым началом.
    """
    if not blob:
        return None
    prefix, middle, suffix = minimal_change_span(old, new)
    if not middle.strip():
        return False
    left = prefix[-context_chars:]
    right = suffix[:context_chars]
    needle = _compact_textlayer(left + middle + right)
    if len(needle) < 6:
        return False
    return needle in _compact_textlayer(blob)


def _extract_json_object(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty model response")
    # Strip optional markdown fences.
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise
        data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise TypeError("response is not a JSON object")
    return data


def parse_review_response(raw: str, expected_block_id: str) -> ParagraphReview:
    data = _extract_json_object(raw)
    review = ParagraphReview.model_validate(data)
    if not review.block_id:
        raise ValueError("model response missing block_id")
    if review.block_id != expected_block_id:
        raise ValueError(
            f"block_id mismatch: got {review.block_id!r}, expected {expected_block_id!r}"
        )
    return review


def _record_from(
    block_id: str,
    corr: Correction,
    *,
    reason: str | None = None,
) -> CorrectionRecord:
    return CorrectionRecord(
        block_id=block_id,
        operation=corr.operation,
        category=corr.category,
        confidence=corr.confidence,
        old=corr.old,
        new=corr.new,
        explanation=corr.explanation,
        reason=reason,
    )


def _export_corrected_artifacts(
    doc: Any,
    out_dir: Path,
    docling_cfg: dict[str, Any],
) -> dict[str, str]:
    from docling_core.types.doc import ImageRefMode

    files: dict[str, str] = {}
    md_path = out_dir / "result.corrected.md"
    md_text = doc.export_to_markdown(image_placeholder="<!-- image -->")
    if bool(docling_cfg.get("number_images_in_text", True)):
        placeholder = str(docling_cfg.get("image_text_placeholder", "{n}. img"))
        md_text = number_images_in_text(md_text, pattern=placeholder)
    if bool(docling_cfg.get("bold_figure_captions", True)):
        md_text = bold_figure_captions_in_markdown(md_text)
    md_path.write_text(md_text, encoding="utf-8")
    files["result.corrected.md"] = str(md_path)

    html_full = doc.export_to_html(image_mode=ImageRefMode.PLACEHOLDER)
    html = (
        _html_body_fragment(html_full)
        if bool(docling_cfg.get("html_fragment", True))
        else html_full
    )
    if bool(docling_cfg.get("html_captions_only", True)):
        html = strip_images_keep_captions(
            html,
            bold_captions=bool(docling_cfg.get("bold_figure_captions", True)),
        )
    html_path = out_dir / "result.corrected.html"
    html_path.write_text(html, encoding="utf-8-sig")
    files["result.corrected.html"] = str(html_path)

    json_path = out_dir / "result.corrected.json"
    json_path.write_text(
        json.dumps(doc.export_to_dict(), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    files["result.corrected.json"] = str(json_path)
    return files


def _write_review_report(report: CorrectionsReport, path: Path) -> None:
    lines = [
        f"# Correction review — {Path(report.source).name}",
        "",
        f"- model: `{report.model}`",
        f"- prompt: `{report.prompt_version}`",
        f"- dry_run: `{report.dry_run}`",
        f"- requests: {report.usage.requests} (cached {report.usage.cached_requests})",
        (
            f"- tokens: prompt={report.usage.prompt_tokens}, "
            f"completion={report.usage.completion_tokens}"
        ),
        (
            f"- billed tokens: prompt={report.usage.billed_prompt_tokens}, "
            f"completion={report.usage.billed_completion_tokens}"
        ),
        f"- {format_cost_line(report.usage.cost)}",
        "",
        "## Applied",
        "",
    ]
    if not report.applied:
        lines.append("_нет_")
    for item in report.applied:
        lines.extend(
            [
                f"### `{item.block_id}` · {item.category} · conf={item.confidence:.2f}",
                f"- {item.old}",
                f"+ {item.new}",
                "",
            ]
        )
    lines.extend(["## Rejected", ""])
    if not report.rejected:
        lines.append("_нет_")
    for item in report.rejected:
        lines.extend(
            [
                f"### `{item.block_id}` · {item.category}",
                f"- {item.old}",
                f"+ {item.new}",
                f"reason: {item.reason}",
                "",
            ]
        )

    path.write_text("\n".join(lines), encoding="utf-8")

    # Lightweight HTML twin for browser preview.
    html_lines = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'>",
        f"<title>Correction review — {html.escape(Path(report.source).name)}</title>",
        ("<style>body{font-family:Segoe UI,sans-serif;max-width:960px;margin:2rem auto;"
        "line-height:1.45} pre.diff{background:#f6f8fa;padding:0.75rem 1rem;"
        "border-radius:6px;white-space:pre-wrap} .del{color:#a40e26} .add{color:#116329}"
        "h2{margin-top:2rem}</style></head><body>"),
        f"<h1>Correction review — {html.escape(Path(report.source).name)}</h1>",
        (
            f"<p>model <code>{html.escape(report.model)}</code>; "
            f"dry_run={report.dry_run}; requests={report.usage.requests}; "
            f"{html.escape(format_cost_line(report.usage.cost))}</p>"
        ),
    ]
    for title, bucket in (
        ("Applied", report.applied),
        ("Rejected", report.rejected),
    ):
        html_lines.append(f"<h2>{title}</h2>")
        if not bucket:
            html_lines.append("<p><em>нет</em></p>")
            continue
        for item in bucket:
            html_lines.append(
                f"<h3><code>{html.escape(item.block_id)}</code> · "
                f"{html.escape(item.category)} · {item.confidence:.2f}</h3>"
            )
            html_lines.append("<pre class='diff'>")
            html_lines.append(
                f"<span class='del'>- {html.escape(item.old)}</span>\n"
                f"<span class='add'>+ {html.escape(item.new)}</span>"
            )
            html_lines.append("</pre>")
            if item.reason:
                html_lines.append(f"<p>{html.escape(item.reason)}</p>")
    html_lines.append("</body></html>")
    path.with_suffix(".html").write_text("\n".join(html_lines), encoding="utf-8")


def run_correction(
    out_dir: Path,
    config: dict[str, Any],
    *,
    apply: bool = False,
    check_all: bool = False,
    force: bool = False,
    provider: CorrectionProvider | None = None,
    pdf_path: Path | None = None,
) -> CorrectionRunResult:
    """Run neural correction for one Docling output directory."""
    out_dir = Path(out_dir)
    # P08: provenance до provider/cache/чтения result и любых записей.
    from pdfbench.manifest import correct_provenance_ok

    ok_prov, prov_reason = correct_provenance_ok(out_dir, pdf_path)
    if not ok_prov:
        raise ValueError(
            f"correct отказан: provenance/вход не подтверждён ({prov_reason})"
        )

    corr_cfg = dict(config.get("correction") or {})
    result_json = out_dir / "result.json"
    if not result_json.exists():
        raise FileNotFoundError(f"Нет result.json: {result_json}")

    report_path = out_dir / "corrections.json"

    model = str(corr_cfg.get("model") or "openai/gpt-oss-120b")
    temperature = float(corr_cfg.get("temperature", 0))
    context_window = int(corr_cfg.get("context_window_tokens") or 131072)
    max_tokens = int(
        corr_cfg.get("max_completion_tokens")
        or corr_cfg.get("max_tokens")
        or 1500
    )
    # Cap by context window headroom; keep paragraph replies small by default.
    max_tokens = max(256, min(max_tokens, max(1024, context_window - 4096)))
    context_paragraphs = max(1, int(corr_cfg.get("context_paragraphs") or 1))
    max_change_ratio = float(corr_cfg.get("max_change_ratio", 0.15))
    suspicious_only = bool(corr_cfg.get("suspicious_only", True)) and not check_all
    pricing_cfg = dict(corr_cfg.get("pricing") or {})

    cache_root = out_dir / ".correction_cache"
    cache = CorrectionCache(cache_root, enabled=bool(corr_cfg.get("cache", True)))
    # --force skips reading cache so requests are redone (writes still allowed).

    if provider is None:
        provider = get_provider(str(corr_cfg.get("provider") or "cloud_ru"), corr_cfg)

    doc = load_docling_document(result_json)
    # На старых result.json без перегона Docling: lexical/geo unglue + вставки + склейка.
    docling_cfg = dict(config.get("docling") or {})
    if bool(docling_cfg.get("promote_meta_identifiers", True)):
        promote_meta_identifiers(doc)
    if bool(docling_cfg.get("cleanup_text", True)):
        cleanup_document_texts(doc)
    if (
        bool(docling_cfg.get("unglue_dropcaps_geometric", True))
        and pdf_path is not None
        and pdf_path.exists()
    ):
        unglue_dropcaps_geometric(
            doc,
            pdf_path,
            size_ratio=float(docling_cfg.get("dropcap_size_ratio", 1.35)),
            gap_ratio=float(docling_cfg.get("dropcap_gap_ratio", 1.8)),
        )
    extract_inline_artifacts(doc)
    merge_broken_paragraphs(doc)
    items = _iter_eligible(doc)
    textlayer = _textlayer_blob(pdf_path)

    report = CorrectionsReport(
        source=str(result_json),
        model=model,
        prompt_version=PROMPT_VERSION,
        dry_run=not apply,
    )

    pending_ops: list[tuple[Any, Correction]] = []
    reviewed = 0

    for idx, item in enumerate(items):
        target_text = (item.text or "").strip()
        prev_item = items[idx - 1] if idx > 0 else None
        next_item = items[idx + 1] if idx + 1 < len(items) else None
        prev_near = (prev_item.text or "").strip() if prev_item else None
        next_near = (next_item.text or "").strip() if next_item else None

        prev_slice = items[max(0, idx - context_paragraphs) : idx]
        next_slice = items[idx + 1 : idx + 1 + context_paragraphs]
        prev_text = "\n\n".join(
            (p.text or "").strip() for p in prev_slice if (p.text or "").strip()
        ) or None
        next_text = "\n\n".join(
            (p.text or "").strip() for p in next_slice if (p.text or "").strip()
        ) or None

        if suspicious_only and not looks_suspicious(
            target_text, previous_text=prev_near, next_text=next_near
        ):
            continue

        reviewed += 1
        block_id = _item_id(item)
        request = ReviewRequest(
            previous=ContextBlock(
                id=_item_id(prev_slice[0]) if prev_slice else "prev",
                text=prev_text or "",
            )
            if prev_text
            else None,
            target=ContextBlock(id=block_id, text=target_text),
            next=ContextBlock(
                id=_item_id(next_slice[0]) if next_slice else "next",
                text=next_text or "",
            )
            if next_text
            else None,
        )
        payload = request.model_dump_json()
        cache_key = make_cache_key(
            model=model,
            prompt_version=PROMPT_VERSION,
            previous_text=prev_text or "",
            target_text=target_text,
            next_text=next_text or "",
        )
        cached = None if force else cache.get(cache_key)
        if cached and isinstance(cached.get("content"), str):
            raw_content = cached["content"]
            prompt_tokens = int(cached.get("prompt_tokens") or 0)
            completion_tokens = int(cached.get("completion_tokens") or 0)
            report.usage.add(
                cached_requests=1,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                billed=False,
            )
        else:
            try:
                result = provider.complete(
                    system=SYSTEM_PROMPT,
                    user=build_user_payload(payload),
                    model=model,
                    temperature=temperature,
                    max_completion_tokens=max_tokens,
                )
            except MissingApiKeyError:
                raise
            raw_content = result.content
            report.usage.add(
                requests=1,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                billed=True,
            )
            # Do not cache empty/truncated replies — retry next run.
            cacheable = bool((raw_content or "").strip())
            if cacheable:
                try:
                    _extract_json_object(raw_content)
                except Exception:
                    cacheable = False
            if cacheable:
                cache.set(
                    cache_key,
                    {
                        "content": raw_content,
                        "prompt_tokens": result.prompt_tokens,
                        "completion_tokens": result.completion_tokens,
                    },
                )

        try:
            review = parse_review_response(raw_content, block_id)
        except Exception as exc:
            logger.warning("Невалидный ответ модели для %s: %s", block_id, type(exc).__name__)
            report.rejected.append(
                CorrectionRecord(
                    block_id=block_id,
                    operation="replace",
                    category="ocr_typo",
                    confidence=0.0,
                    old=target_text[:200],
                    new="",
                    reason=f"invalid model JSON: {type(exc).__name__}",
                )
            )
            continue

        if review.status == "ok" or not review.corrections:
            continue

        working_text = item.text or ""
        for corr in review.corrections:
            corr = reclassify_whitespace_category(corr)
            confirms = None
            if corr.category in {"ocr_typo", "punctuation"}:
                confirms = _textlayer_confirms(corr.old, corr.new, textlayer)
            verdict = validate_correction(
                block_text=working_text,
                correction=corr,
                max_change_ratio=max_change_ratio,
                auto_categories=AUTO_CATEGORIES,
                textlayer_confirms=confirms,
            )
            if not verdict.ok:
                report.rejected.append(
                    _record_from(block_id, corr, reason=verdict.reason)
                )
                continue

            # Extra gate for merge.
            if corr.operation == "merge_with_next":
                if next_item is None:
                    report.rejected.append(
                        _record_from(block_id, corr, reason="no next block")
                    )
                    continue
                if not is_eligible_text_block(next_item):
                    report.rejected.append(
                        _record_from(block_id, corr, reason="next block not eligible")
                    )
                    continue

            report.applied.append(_record_from(block_id, corr))
            pending_ops.append((item, corr))
            if corr.operation == "replace":
                working_text = working_text.replace(corr.old, corr.new, 1)

    if apply and pending_ops:
        to_delete: list[Any] = []
        # Apply in reverse reading order so merges don't invalidate later indices.
        for item, corr in reversed(pending_ops):
            if corr.operation == "replace":
                text = item.text or ""
                if corr.old in text:
                    item.text = text.replace(corr.old, corr.new, 1)
                    if hasattr(item, "orig") and item.orig:
                        item.orig = item.orig.replace(corr.old, corr.new, 1)
            elif corr.operation == "merge_with_next":
                # Find current next eligible neighbor at apply time.
                eligible = _iter_eligible(doc)
                try:
                    pos = next(i for i, it in enumerate(eligible) if it is item)
                except StopIteration:
                    continue
                if pos + 1 >= len(eligible):
                    continue
                nxt = eligible[pos + 1]
                item.text = corr.new
                if hasattr(item, "orig"):
                    item.orig = corr.new
                to_delete.append(nxt)
        if to_delete:
            uniq = []
            seen: set[int] = set()
            for node in to_delete:
                if id(node) in seen:
                    continue
                seen.add(id(node))
                uniq.append(node)
            doc.delete_items(node_items=uniq)

        _export_corrected_artifacts(doc, out_dir, config.get("docling") or {})
    elif apply and not pending_ops:
        logger.info("Нечего применять — corrected-файлы не созданы")

    report.usage.cost = estimate_cost(
        report.usage.billed_prompt_tokens,
        report.usage.billed_completion_tokens,
        input_per_million=float(
            pricing_cfg.get("input_per_million", 15.86)
        ),
        output_per_million=float(
            pricing_cfg.get("output_per_million", 61.00)
        ),
        currency=str(pricing_cfg.get("currency") or "RUB"),
    )
    report.extra["reviewed_blocks"] = reviewed
    report.extra["pending_ops"] = len(pending_ops)
    report.extra["context_paragraphs"] = context_paragraphs
    report.extra["max_completion_tokens"] = max_tokens
    report.extra["context_window_tokens"] = context_window
    report.model_dump_json_file(report_path)
    _write_review_report(report, out_dir / "correction-review.md")
    # P07: применённые и отклонённые правки — в общий журнал изменений.
    changes = ChangeLog(out_dir / "changes.jsonl", document_id=out_dir.name)
    record_correction_report(changes, report)

    # P08: этап correct в manifest (changes.jsonl не участвует в reuse по хешу).
    try:
        from pdfbench.manifest import update_manifest_after_correct

        update_manifest_after_correct(
            out_dir,
            pdf_path,
            config,
            status="done" if apply else "skipped",
        )
    except Exception:
        logger.exception("Не удалось обновить manifest после correct")

    return CorrectionRunResult(
        report=report,
        out_dir=out_dir,
        applied_count=len(report.applied),
        reviewed_blocks=reviewed,
    )


def resolve_doc_dir(output_root: Path, pdf_stem: str) -> Path:
    return output_root / "docling" / Path(pdf_stem).stem
