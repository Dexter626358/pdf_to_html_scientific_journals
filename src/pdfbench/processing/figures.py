"""Figures, captions and chart-overlay cleanup (P09)."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from pdfbench.processing._common import (
    _bbox_xyxy,
    _containment_ratio,
    _expand_bbox,
    _item_page_no,
    _y_overlap_ratio,
)

logger = logging.getLogger(__name__)



_FIGURE_CAPTION_START_RE = re.compile(
    r"^(?:Ил\.|Иллюстрация|Рис\.|Рисунок|Fig\.|Figure|Табл\.|Таблица|Table)\s*[\d.:)]",
    flags=re.IGNORECASE,
)



def is_figure_caption_text(text: str) -> bool:
    """True for typical figure/table captions like ``Ил. 1. …`` / ``Рис. 2. …``."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    s = s.strip("*").strip()
    return bool(s and _FIGURE_CAPTION_START_RE.match(s))



def bold_figure_captions_in_markdown(text: str) -> str:
    """Обернуть подписи к рисункам/таблицам в ``**…**`` (Markdown)."""
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        raw = line.rstrip("\r\n")
        ending = line[len(raw) :]
        stripped = raw.strip()
        if (
            stripped
            and is_figure_caption_text(stripped)
            and not (stripped.startswith("**") and stripped.endswith("**"))
        ):
            indent = raw[: len(raw) - len(raw.lstrip())]
            out.append(f"{indent}**{stripped}**{ending}")
        else:
            out.append(line)
    return "".join(out)



def strip_images_keep_captions(html: str, *, bold_captions: bool = True) -> str:
    """Remove <img> / image placeholders; keep figure captions as paragraphs."""
    out = re.sub(r"<img\b[^>]*/?>", "", html, flags=re.IGNORECASE)
    out = re.sub(r"<!--\s*image\s*-->", "", out, flags=re.IGNORECASE)

    def _figure_to_caption(match: re.Match[str]) -> str:
        block = match.group(0)
        cap = re.search(
            r"<figcaption\b[^>]*>(.*?)</figcaption>",
            block,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if not cap:
            return ""
        text = re.sub(r"</?div\b[^>]*>", "", cap.group(1), flags=re.IGNORECASE)
        text = re.sub(r"</?strong\b[^>]*>", "", text, flags=re.IGNORECASE)
        text = re.sub(r"</?b\b[^>]*>", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return ""
        if bold_captions and is_figure_caption_text(text):
            return f"<p><strong>{text}</strong></p>"
        return f"<p>{text}</p>"

    out = re.sub(
        r"<figure\b[^>]*>.*?</figure>",
        _figure_to_caption,
        out,
        flags=re.IGNORECASE | re.DOTALL,
    )
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out



def _is_chart_junk_text(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    if len(t) <= 12 and re.fullmatch(r"[\d\s.,·×xX−\-–—°%]+", t):
        return True
    if len(t) <= 40 and re.fullmatch(r"[\d\s]+", t):
        return True
    if len(t) <= 4 and re.fullmatch(r"[a-zA-Zа-яА-ЯёЁ]\)?", t):
        return True
    if re.fullmatch(r"\(\s*[а-яa-z]\s*\)", t, flags=re.IGNORECASE):
        return True
    # Legend-like: "1 К-ВЭС", "2 К-ВЭС+Н"
    if len(t) <= 40 and re.fullmatch(r"\d+\s+\S.*", t):
        return True
    # Axis / intensity titles and short unit labels
    return bool(
        len(t) <= 60
        and re.search(
            r"(напряжен|удлинен|температур|интенсивност|мпа|ось|axis|"
            r"strain|stress|отн\.?\s*ед|мкм|°\s*c|°\s*с)",
            t,
            flags=re.IGNORECASE,
        )
    )


CHART_TEXT_META_KEY = "pdfbench__chart_text"
CAPTION_REF_META_KEY = "pdfbench__caption_ref"
FIGURE_REF_META_KEY = "pdfbench__figure_ref"


def _set_meta(item: Any, key: str, value: Any) -> None:
    """Записать значение в meta.pdfbench__<key> (переживает export, как P02)."""
    from docling_core.types.doc import BaseMeta

    payload: dict[str, Any] = {}
    existing = getattr(item, "meta", None)
    if existing is not None:
        try:
            payload = existing.model_dump(exclude_none=True)
        except Exception:
            payload = {}
    payload[key] = value
    try:
        item.meta = BaseMeta.model_validate(payload)
    except Exception:
        try:
            setattr(item, key, value)
        except Exception:
            pass


def _get_meta(item: Any, key: str) -> Any:
    meta = getattr(item, "meta", None)
    if meta is not None:
        try:
            return meta.model_dump(exclude_none=True).get(key)
        except Exception:
            pass
    return getattr(item, key, None)


def get_chart_text(picture: Any) -> list[str]:
    """Текст осей/легенд, сохранённый на рисунке (P14)."""
    value = _get_meta(picture, CHART_TEXT_META_KEY)
    return list(value) if isinstance(value, (list, tuple)) else []


def _chart_overlay_candidates(
    doc: Any,
    *,
    margin_ratio: float = 0.08,
    near_margin_ratio: float = 0.35,
    min_containment: float = 0.45,
) -> list[tuple[Any, Any | None]]:
    """Тексты, лежащие на/рядом с рисунками, и сопоставленный рисунок (P14).

    Возвращает пары (item, picture). ``picture`` может быть None, если не
    удалось разрешить parent-ссылку ``#/pictures/N``.
    """
    from docling_core.types.doc import DocItemLabel, TextItem

    keep_labels = {
        DocItemLabel.CAPTION,
        DocItemLabel.SECTION_HEADER,
        DocItemLabel.TITLE,
        DocItemLabel.PAGE_HEADER,
        DocItemLabel.PAGE_FOOTER,
        DocItemLabel.LIST_ITEM,
    }

    pictures = list(getattr(doc, "pictures", []) or [])
    picture_boxes: list[tuple[int, tuple[float, float, float, float], Any]] = []
    for pic in pictures:
        for prov in pic.prov or []:
            picture_boxes.append(
                (
                    int(prov.page_no),
                    _expand_bbox(_bbox_xyxy(prov.bbox), margin_ratio),
                    pic,
                )
            )

    candidates: list[tuple[Any, Any | None]] = []
    for item in getattr(doc, "texts", []) or []:
        if not isinstance(item, TextItem):
            continue
        if item.label in keep_labels:
            continue

        text = (item.text or item.orig or "").strip()
        parent_ref = ""
        if item.parent is not None:
            parent_ref = str(getattr(item.parent, "cref", item.parent) or "")

        # Chart overlays nested under pictures (main source of HTML noise).
        if parent_ref.startswith("#/pictures/"):
            pic = None
            try:
                pic = pictures[int(parent_ref.rsplit("/", 1)[-1])]
            except (ValueError, IndexError):
                pic = None
            candidates.append((item, pic))
            continue

        if not picture_boxes:
            continue
        # Keep substantial paragraphs even near figures.
        if len(text) > 80 and not _is_chart_junk_text(text):
            continue

        junk = _is_chart_junk_text(text)
        for prov in item.prov or []:
            page = int(prov.page_no)
            tb = _bbox_xyxy(prov.bbox)
            matched_pic = None
            for pic_page, pb, pic in picture_boxes:
                if pic_page != page:
                    continue
                if _containment_ratio(tb, pb) >= min_containment:
                    matched_pic = pic
                    break
                near = _expand_bbox(pb, near_margin_ratio)
                if junk and _containment_ratio(tb, near) >= 0.25:
                    matched_pic = pic
                    break
                # Side-by-side chart: only one half detected as picture.
                if junk and _y_overlap_ratio(tb, near) >= 0.5:
                    matched_pic = pic
                    break
            if matched_pic is not None:
                candidates.append((item, matched_pic))
                break

    uniq: list[tuple[Any, Any | None]] = []
    seen: set[int] = set()
    for item, pic in candidates:
        key = id(item)
        if key in seen:
            continue
        seen.add(key)
        uniq.append((item, pic))
    return uniq


def attach_chart_texts_to_pictures(
    doc: Any,
    *,
    margin_ratio: float = 0.08,
    near_margin_ratio: float = 0.35,
    min_containment: float = 0.45,
    changes: Any | None = None,
) -> int:
    """P14: сохранить текст осей/легенд на рисунке до удаления из потока.

    Те же кандидаты, что удаляет prune_chart_overlay_texts, — их текст
    копируется в meta.pdfbench__chart_text рисунка, чтобы информация не
    терялась при вырезании из основного потока статьи.
    Возвращает число рисунков, к которым привязан текст.
    """
    candidates = _chart_overlay_candidates(
        doc,
        margin_ratio=margin_ratio,
        near_margin_ratio=near_margin_ratio,
        min_containment=min_containment,
    )
    per_pic: dict[int, dict[str, Any]] = {}
    for item, pic in candidates:
        if pic is None:
            continue
        text = (getattr(item, "text", None) or getattr(item, "orig", "") or "").strip()
        if not text:
            continue
        entry = per_pic.setdefault(id(pic), {"pic": pic, "texts": []})
        if text not in entry["texts"]:
            entry["texts"].append(text)

    attached = 0
    for entry in per_pic.values():
        pic = entry["pic"]
        texts = entry["texts"]
        if not texts:
            continue
        existing = get_chart_text(pic)
        merged = existing + [t for t in texts if t not in existing]
        _set_meta(pic, CHART_TEXT_META_KEY, merged)
        attached += 1
        if changes is not None:
            changes.record(
                stage="postprocess",
                rule_id="attach_chart_texts",
                decision="applied",
                old="; ".join(texts),
                new="",
                block_id=str(getattr(pic, "self_ref", "") or ""),
                page_no=_item_page_no(pic),
                evidence=f"chart text attached to picture ({len(texts)} fragments)",
            )
    return attached


def prune_chart_overlay_texts(
    doc: Any,
    *,
    margin_ratio: float = 0.08,
    near_margin_ratio: float = 0.35,
    min_containment: float = 0.45,
    changes: Any | None = None,
) -> int:
    """Remove text items that sit on/near figures (axis ticks, legend crumbs).

    Docling often nests chart overlay texts as PictureItem children — those are
    not visited by default ``iterate_items()``, so we scan ``doc.texts`` and
    drop non-caption picture children explicitly. Body-level leftovers from
    side-by-side charts (only one detected as a picture) are removed when they
    look like chart junk and share a Y-band with a picture on the same page.
    """
    uniq = [
        item
        for item, _pic in _chart_overlay_candidates(
            doc,
            margin_ratio=margin_ratio,
            near_margin_ratio=near_margin_ratio,
            min_containment=min_containment,
        )
    ]

    if uniq:
        if changes is not None:
            for node in uniq:
                changes.record(
                    stage="postprocess",
                    rule_id="prune_chart_overlay_texts",
                    decision="deleted",
                    old=str(getattr(node, "text", None) or getattr(node, "orig", "") or ""),
                    block_id=str(getattr(node, "self_ref", "") or ""),
                    page_no=_item_page_no(node),
                )
        doc.delete_items(node_items=uniq)
        logger.info("Убрал текст с графиков: %d фрагментов", len(uniq))
    return len(uniq)



_IMAGE_IN_TEXT_RE = re.compile(
    r"!\[[^\]]*\]\([^)]+\)|<!--\s*image\s*-->",
    flags=re.IGNORECASE,
)



def number_images_in_text(text: str, pattern: str = "{n}. img") -> str:
    """Replace markdown/HTML image embeds with sequential text markers."""
    counter = {"n": 0}

    def _repl(_match: re.Match[str]) -> str:
        counter["n"] += 1
        return pattern.format(n=counter["n"])

    return _IMAGE_IN_TEXT_RE.sub(_repl, text)



_DOCLING_IMAGE_NAME_RE = re.compile(
    r"^image_(\d+)(?:_[0-9a-f]+)?\.(png|jpe?g|webp|gif|tiff?)$",
    flags=re.IGNORECASE,
)



def export_formula_image(
    pdf_path: Path | str,
    *,
    page_no: int,
    bbox_xyxy: tuple[float, float, float, float],
    dest: Path | str,
    padding: float = 4.0,
    zoom: float = 3.0,
) -> bool:
    """P12: экспорт PNG кропа формульной области PDF (top-left bbox)."""
    import pymupdf

    path = Path(pdf_path)
    dest_path = Path(dest)
    if not path.is_file() or page_no < 1:
        return False
    try:
        pdf = pymupdf.open(path)
    except Exception as exc:
        logger.warning("export_formula_image: не открыл PDF (%s): %s", path, exc)
        return False
    try:
        if page_no > pdf.page_count:
            return False
        page = pdf[page_no - 1]
        x0, y0, x1, y1 = bbox_xyxy
        clip = pymupdf.Rect(
            x0 - padding,
            y0 - padding,
            x1 + padding,
            y1 + padding,
        )
        clip = clip & page.rect
        if clip.is_empty or clip.width < 1 or clip.height < 1:
            return False
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False)
        pix.save(str(dest_path))
        return dest_path.is_file()
    except Exception as exc:
        logger.warning("export_formula_image failed (%s p%s): %s", path, page_no, exc)
        return False
    finally:
        pdf.close()


def rename_exported_images(
    image_dir: Path,
    pattern: str = "Img {n}",
) -> list[Path]:
    """Rename Docling artifact files to sequential names (``Img 1.png``, …).

    Returns the final paths in order. Non-matching files are left untouched.
    """
    if not image_dir.is_dir():
        return []

    found: list[tuple[int, Path]] = []
    for path in image_dir.iterdir():
        if not path.is_file():
            continue
        match = _DOCLING_IMAGE_NAME_RE.match(path.name)
        if match:
            found.append((int(match.group(1)), path))

    found.sort(key=lambda item: (item[0], item[1].name))
    if not found:
        return []

    # Two-phase rename avoids collisions with the target names.
    temps: list[tuple[Path, Path, str]] = []
    for index, (_ord, src) in enumerate(found, start=1):
        ext = src.suffix.lower()
        stem = pattern.format(n=index)
        # Windows forbids trailing dots/spaces in the final component.
        stem = stem.rstrip(". ").strip() or f"Img {index}"
        dest = image_dir / f"{stem}{ext}"
        temp = image_dir / f".__ren_{index:04d}{ext}"
        src.rename(temp)
        temps.append((temp, dest, ext))

    result: list[Path] = []
    for temp, dest, _ext in temps:
        if dest.exists() and dest != temp:
            dest.unlink()
        temp.rename(dest)
        result.append(dest)
    return result


def link_figure_captions(
    doc: Any,
    *,
    max_gap_ratio: float = 0.6,
    min_gap_pt: float = 30.0,
    x_overlap_min: float = 0.3,
    changes: Any | None = None,
) -> int:
    """P14: привязать подпись к ближайшему рисунку по странице и координатам.

    Кандидаты — подписи (CAPTION или текст вида «Ил. N. …») на той же
    странице с горизонтальным перекрытием и вертикальным зазором снизу или
    сверху. Ближайшая пара связывается двусторонне:
    picture.meta.pdfbench__caption_ref ↔ caption.meta.pdfbench__figure_ref.
    Возвращает число созданных связей.
    """
    from docling_core.types.doc import DocItemLabel, TextItem

    pictures = list(getattr(doc, "pictures", []) or [])
    captions: list[Any] = []
    for item in getattr(doc, "texts", []) or []:
        if not isinstance(item, TextItem):
            continue
        text = (getattr(item, "text", None) or getattr(item, "orig", "") or "").strip()
        if not text:
            continue
        if item.label == DocItemLabel.CAPTION or is_figure_caption_text(text):
            captions.append(item)
    if not pictures or not captions:
        return 0

    def _raw(prov: Any) -> tuple[float, float, float, float]:
        bbox = prov.bbox
        return (
            float(bbox.l),
            float(bbox.t),
            float(bbox.r),
            float(bbox.b),
        )

    def _is_bottomleft(prov: Any) -> bool:
        return "BOTTOMLEFT" in str(
            getattr(prov.bbox, "coord_origin", "")
        ).upper()

    def _gap(pic_prov: Any, cap_prov: Any) -> float | None:
        """Вертикальный зазор подписи (снизу или сверху) относительно рисунка."""
        pl, pt, pr, pb = _raw(pic_prov)
        cl, ct, cr, cb = _raw(cap_prov)
        pic_h = abs(pt - pb) or 1.0
        max_gap = max(pic_h * max_gap_ratio, min_gap_pt)
        x0, x1 = max(pl, cl), min(pr, cr)
        overlap = max(0.0, x1 - x0)
        cap_w = abs(cr - cl) or 1.0
        if overlap / cap_w < x_overlap_min:
            return None
        if _is_bottomleft(pic_prov):
            below = pb - ct  # подпись под рисунком: её верх ниже низа рисунка
            above = cb - pt  # подпись над рисунком
        else:
            below = ct - pb
            above = pt - cb
        if below >= 0 and below <= max_gap:
            return below
        if above >= 0 and above <= max_gap:
            return above
        return None

    pairs: list[tuple[float, Any, Any]] = []
    for pic in pictures:
        for pprov in pic.prov or []:
            ppage = int(pprov.page_no)
            for cap in captions:
                for cprov in cap.prov or []:
                    if int(cprov.page_no) != ppage:
                        continue
                    gap = _gap(pprov, cprov)
                    if gap is not None:
                        pairs.append((gap, pic, cap))

    pairs.sort(key=lambda item: item[0])
    used_caps: set[int] = set()
    used_pics: set[int] = set()
    linked = 0
    for gap, pic, cap in pairs:
        if id(pic) in used_pics or id(cap) in used_caps:
            continue
        used_pics.add(id(pic))
        used_caps.add(id(cap))
        pic_ref = str(getattr(pic, "self_ref", "") or "")
        cap_ref = str(getattr(cap, "self_ref", "") or "")
        _set_meta(pic, CAPTION_REF_META_KEY, cap_ref)
        _set_meta(cap, FIGURE_REF_META_KEY, pic_ref)
        linked += 1
        if changes is not None:
            changes.record(
                stage="postprocess",
                rule_id="link_figure_captions",
                decision="linked",
                old=str(getattr(cap, "text", None) or getattr(cap, "orig", "") or ""),
                new=pic_ref,
                block_id=cap_ref,
                page_no=_item_page_no(cap),
                evidence=f"gap={gap:.1f}pt",
                reason="figure_caption_link",
            )
    return linked


__all__ = [
    "attach_chart_texts_to_pictures",
    "bold_figure_captions_in_markdown",
    "export_formula_image",
    "get_chart_text",
    "is_figure_caption_text",
    "link_figure_captions",
    "number_images_in_text",
    "prune_chart_overlay_texts",
    "rename_exported_images",
    "strip_images_keep_captions",
]
