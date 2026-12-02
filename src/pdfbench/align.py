"""Block alignment and comparison metrics."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from pdfbench.schema import Block, Document
from pdfbench.text_norm import normalize_text, tokenize


def iou(a: list[float], b: list[float]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    iw, ih = max(0.0, ix1 - ix0), max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
    area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def text_similarity(a: str, b: str) -> float:
    na = normalize_text(a)
    nb = normalize_text(b)
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    return fuzz.token_set_ratio(na, nb) / 100.0


def kendall_tau_distance(orders_a: list[int], orders_b: list[int]) -> float:
    """Normalized Kendall tau distance in [0, 1] (0 = identical order)."""
    n = len(orders_a)
    if n < 2:
        return 0.0
    # ranks of matched pairs already aligned by index
    discordant = 0
    total = 0
    for i in range(n):
        for j in range(i + 1, n):
            total += 1
            sign_a = (orders_a[i] - orders_a[j]) > 0
            sign_b = (orders_b[i] - orders_b[j]) > 0
            if sign_a != sign_b:
                discordant += 1
    return discordant / total if total else 0.0


@dataclass
class PairMatch:
    a_id: str | None
    b_id: str | None
    score: float
    text_sim: float
    type_match: bool | None
    method: str


@dataclass
class AlignReport:
    pdf: str
    engine_a: str
    engine_b: str
    matched: int = 0
    only_a: int = 0
    only_b: int = 0
    matched_ratio: float = 0.0
    type_agreement: float | None = None
    text_sim_mean: float | None = None
    text_sim_min: float | None = None
    count_diff: dict[str, dict[str, int]] = field(default_factory=dict)
    kendall_distance: float | None = None
    text_loss_a: float | None = None
    text_loss_b: float | None = None
    matches: list[PairMatch] = field(default_factory=list)
    disagreements: list[dict[str, Any]] = field(default_factory=list)


def _count_types(blocks: list[Block]) -> dict[str, int]:
    c = Counter(b.type.value for b in blocks)
    keys = ["heading", "table", "figure", "formula", "title"]
    return {k: int(c.get(k, 0)) for k in keys}


def text_loss_ratio(reference_text: str, engine_blocks: list[Block]) -> float:
    ref_tokens = tokenize(reference_text)
    if not ref_tokens:
        return 0.0
    eng_tokens = set(tokenize(" ".join(b.text for b in engine_blocks if b.text)))
    missing = sum(1 for t in ref_tokens if t not in eng_tokens)
    return missing / len(ref_tokens)


def align_documents(
    doc_a: Document,
    doc_b: Document,
    *,
    iou_threshold: float = 0.3,
    text_threshold: float = 0.9,
    reading_order_window: int = 8,
    reference_text: str | None = None,
) -> AlignReport:
    report = AlignReport(
        pdf=doc_a.source_pdf,
        engine_a=doc_a.engine,
        engine_b=doc_b.engine,
    )
    a_blocks = list(doc_a.blocks)
    b_blocks = list(doc_b.blocks)
    used_b: set[int] = set()
    matches: list[tuple[Block, Block, float, float, str]] = []

    for ai, a in enumerate(a_blocks):
        best_j = -1
        best_score = -1.0
        best_ts = 0.0
        best_method = "none"
        for bj, b in enumerate(b_blocks):
            if bj in used_b:
                continue
            if a.page != b.page:
                continue
            score = 0.0
            method = "text"
            if a.bbox and b.bbox:
                # Spec: when both have bbox, match by IoU only (no text fallback).
                score = iou(a.bbox, b.bbox)
                method = "iou"
            else:
                if abs(a.reading_order - b.reading_order) > reading_order_window:
                    continue
                score = text_similarity(a.text, b.text)
                method = "text"
            if score > best_score:
                best_score = score
                best_j = bj
                best_ts = text_similarity(a.text, b.text)
                best_method = method
        min_accept = iou_threshold if best_method == "iou" else 0.5
        if best_j >= 0 and best_score >= min_accept:
            used_b.add(best_j)
            b = b_blocks[best_j]
            matches.append((a, b, best_score, best_ts, best_method))
        else:
            report.only_a += 1
            report.disagreements.append(
                {
                    "page": a.page,
                    "bbox": a.bbox,
                    "reason": "only_a",
                    "a": {"id": a.id, "type": a.type.value, "text": a.text[:500]},
                    "b": None,
                }
            )

    report.only_b = len(b_blocks) - len(used_b)
    for bj, b in enumerate(b_blocks):
        if bj not in used_b:
            report.disagreements.append(
                {
                    "page": b.page,
                    "bbox": b.bbox,
                    "reason": "only_b",
                    "a": None,
                    "b": {"id": b.id, "type": b.type.value, "text": b.text[:500]},
                }
            )

    report.matched = len(matches)
    denom = report.matched + report.only_a + report.only_b
    report.matched_ratio = report.matched / denom if denom else 1.0

    type_ok = 0
    sims: list[float] = []
    orders_a: list[int] = []
    orders_b: list[int] = []
    for a, b, score, ts, method in matches:
        type_same = a.type == b.type
        if type_same:
            type_ok += 1
        sims.append(ts)
        orders_a.append(a.reading_order)
        orders_b.append(b.reading_order)
        report.matches.append(
            PairMatch(
                a_id=a.id,
                b_id=b.id,
                score=score,
                text_sim=ts,
                type_match=type_same,
                method=method,
            )
        )
        if (not type_same) or ts < text_threshold:
            report.disagreements.append(
                {
                    "page": a.page,
                    "bbox": a.bbox or b.bbox,
                    "reason": "type_or_text_mismatch",
                    "a": {"id": a.id, "type": a.type.value, "text": a.text[:500]},
                    "b": {"id": b.id, "type": b.type.value, "text": b.text[:500]},
                    "text_sim": ts,
                }
            )

    if matches:
        report.type_agreement = type_ok / len(matches)
        report.text_sim_mean = sum(sims) / len(sims)
        report.text_sim_min = min(sims)
        report.kendall_distance = kendall_tau_distance(orders_a, orders_b)

    ca = _count_types(a_blocks)
    cb = _count_types(b_blocks)
    report.count_diff = {
        k: {"a": ca[k], "b": cb[k], "delta": ca[k] - cb[k]} for k in ca
    }

    if reference_text is not None:
        report.text_loss_a = text_loss_ratio(reference_text, a_blocks)
        report.text_loss_b = text_loss_ratio(reference_text, b_blocks)

    return report


def save_align_report(report: AlignReport, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{Path(report.pdf).stem}__{report.engine_a}__{report.engine_b}"
    payload = {
        "pdf": report.pdf,
        "engine_a": report.engine_a,
        "engine_b": report.engine_b,
        "matched": report.matched,
        "only_a": report.only_a,
        "only_b": report.only_b,
        "matched_ratio": report.matched_ratio,
        "type_agreement": report.type_agreement,
        "text_sim_mean": report.text_sim_mean,
        "text_sim_min": report.text_sim_min,
        "count_diff": report.count_diff,
        "kendall_distance": report.kendall_distance,
        "text_loss_a": report.text_loss_a,
        "text_loss_b": report.text_loss_b,
        "matches": [asdict(m) for m in report.matches],
    }
    (out_dir / f"{stem}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / f"{stem}__disagreements.json").write_text(
        json.dumps(report.disagreements, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    # Also write per-pdf disagreements.json in engine folders? Spec: disagreements.json per PDF
    # Store under _align/<pdf>/disagreements.json aggregated
    pdf_dir = out_dir / Path(report.pdf).stem
    pdf_dir.mkdir(parents=True, exist_ok=True)
    disc_path = pdf_dir / "disagreements.json"
    existing: list[Any] = []
    if disc_path.exists():
        existing = json.loads(disc_path.read_text(encoding="utf-8"))
    existing.append(
        {
            "pair": [report.engine_a, report.engine_b],
            "items": report.disagreements,
        }
    )
    disc_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
