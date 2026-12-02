"""Shared geometry / HTML helpers for processing modules (P09)."""

from __future__ import annotations

import re
from typing import Any



def _unwrap_top_level_page_divs(content: str) -> str:
    """Unwrap outer <div class='page'>...</div> without cutting nested </div>."""
    open_re = re.compile(r"<div\s+class=['\"]page['\"]\s*>", flags=re.IGNORECASE)
    tag_re = re.compile(r"</?div\b[^>]*>", flags=re.IGNORECASE)

    parts: list[str] = []
    pos = 0
    while True:
        m = open_re.search(content, pos)
        if not m:
            tail = content[pos:].strip()
            if tail:
                parts.append(tail)
            break
        before = content[pos : m.start()].strip()
        if before:
            parts.append(before)
        depth = 0
        inner_start = m.end()
        end = None
        for tag in tag_re.finditer(content, m.start()):
            token = tag.group(0)
            if token.lower().startswith("</div"):
                depth -= 1
                if depth == 0:
                    end = tag.start()
                    pos = tag.end()
                    break
            else:
                # opening <div ...>
                depth += 1
        if end is None:
            # Malformed markup — keep remainder as-is
            parts.append(content[m.start() :].strip())
            break
        inner = content[inner_start:end].strip()
        if inner:
            parts.append(inner)
    return "\n".join(parts)



def _html_body_fragment(html: str) -> str:
    """Return content tags only: no DOCTYPE/html/head/body and no outer page divs."""
    match = re.search(r"<body[^>]*>(.*?)</body>", html, flags=re.IGNORECASE | re.DOTALL)
    if match:
        content = match.group(1).strip()
    else:
        content = re.sub(
            r"<head\b[^>]*>.*?</head>",
            "",
            html,
            count=1,
            flags=re.IGNORECASE | re.DOTALL,
        )
        content = re.sub(r"<!DOCTYPE[^>]*>", "", content, flags=re.IGNORECASE)
        content = re.sub(r"</?html\b[^>]*>", "", content, flags=re.IGNORECASE)
        content = re.sub(r"</?body\b[^>]*>", "", content, flags=re.IGNORECASE)
        content = content.strip()

    if re.search(r"<div\s+class=['\"]page['\"]\s*>", content, flags=re.IGNORECASE):
        content = _unwrap_top_level_page_divs(content)

    return content.strip() + "\n"



def _bbox_xyxy(bbox: Any) -> tuple[float, float, float, float]:
    """Normalize Docling bbox to (x0, y0, x1, y1) in the same coordinate origin."""
    l = float(bbox.l)
    r = float(bbox.r)
    t = float(bbox.t)
    b = float(bbox.b)
    return (min(l, r), min(b, t), max(l, r), max(b, t))



def _expand_bbox(
    box: tuple[float, float, float, float], margin_ratio: float
) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = box
    w, h = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    mx, my = w * margin_ratio, h * margin_ratio
    return (x0 - mx, y0 - my, x1 + mx, y1 + my)



def _containment_ratio(
    inner: tuple[float, float, float, float],
    outer: tuple[float, float, float, float],
) -> float:
    ix0, iy0, ix1, iy1 = inner
    ox0, oy0, ox1, oy1 = outer
    cx0, cy0 = max(ix0, ox0), max(iy0, oy0)
    cx1, cy1 = min(ix1, ox1), min(iy1, oy1)
    iw, ih = max(0.0, cx1 - cx0), max(0.0, cy1 - cy0)
    inter = iw * ih
    area = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    return inter / area if area > 0 else 0.0



def _y_overlap_ratio(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    """Fraction of `a`'s height that overlaps `b` in Y."""
    _, ay0, _, ay1 = a
    _, by0, _, by1 = b
    oh = max(0.0, min(ay1, by1) - max(ay0, by0))
    h = max(ay1 - ay0, 1e-6)
    return oh / h


_LIT_HEADERS = (
    "ЛИТЕРАТУРА",
    "СПИСОК ЛИТЕРАТУРЫ",
    "REFERENCES",
    "BIBLIOGRAPHY",
    "СПИСОК ИСТОЧНИКОВ",
)



def _overlap_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    return max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)



def _item_bbox_topleft(item: Any, page_height: float) -> tuple[float, float, float, float] | None:
    prov_list = getattr(item, "prov", None) or []
    if not prov_list:
        return None
    prov = prov_list[0]
    bbox = getattr(prov, "bbox", None)
    if bbox is None:
        return None
    # Enum → "CoordOrigin.BOTTOMLEFT"; сравниваем по подстроке.
    origin = str(getattr(bbox, "coord_origin", "BOTTOMLEFT")).upper()
    l, r = float(bbox.l), float(bbox.r)
    t, b = float(bbox.t), float(bbox.b)
    if "BOTTOMLEFT" in origin and page_height:
        y0 = page_height - t
        y1 = page_height - b
        return (l, min(y0, y1), r, max(y0, y1))
    return (l, min(t, b), r, max(t, b))



def _item_page_no(item: Any) -> int | None:
    """Номер страницы по provenance (None, если провенанса нет)."""
    prov = getattr(item, "prov", None) or []
    if not prov:
        return None
    page = getattr(prov[0], "page_no", None)
    try:
        return int(page) if page is not None else None
    except (TypeError, ValueError):
        return None



def _is_literature_header(text: str) -> bool:
    t = re.sub(r"\s+", " ", (text or "").strip()).upper()
    if not t:
        return False
    return any(t == h or t.startswith(h + " ") for h in _LIT_HEADERS)


__all__ = [
    "_bbox_xyxy",
    "_containment_ratio",
    "_expand_bbox",
    "_html_body_fragment",
    "_is_literature_header",
    "_item_bbox_topleft",
    "_item_page_no",
    "_overlap_area",
    "_unwrap_top_level_page_divs",
    "_y_overlap_ratio",
]
