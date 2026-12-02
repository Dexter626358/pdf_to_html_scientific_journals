#!/usr/bin/env python3
"""Скачать PDF статей выпуска RCSI/OJS в data/input.

Пример:
  .\\.venv\\Scripts\\python.exe scripts/download_rcsi_issue.py \\
      https://journals.rcsi.science/0015-3230/issue/view/16512
"""

from __future__ import annotations

import argparse
import email.message
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "input"
USER_AGENT = "pdf-bench/1.0 (+local research; RCSI issue PDF fetcher)"

# На TOC выпуска: /article/view/{articleId}/{galleyId}
VIEW_GALLEY_RE = re.compile(
    r"""href=["']([^"']*?/article/view/(\d+)/(\d+)(?:/[^"']*)?)["']""",
    re.IGNORECASE,
)


def fetch_text(url: str, timeout: float = 60.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, errors="replace")


def parse_filename(content_disposition: str | None, fallback: str) -> str:
    if not content_disposition:
        return fallback
    msg = email.message.EmailMessage()
    msg["Content-Disposition"] = content_disposition
    name = msg.get_filename()
    if name:
        return Path(name).name
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', content_disposition, re.I)
    if m:
        return Path(m.group(1).strip()).name
    return fallback


def discover_galleys(issue_url: str) -> list[tuple[str, str, str]]:
    """Вернуть уникальные (article_id, galley_id, download_url)."""
    html = fetch_text(issue_url)
    base = f"{urlparse(issue_url).scheme}://{urlparse(issue_url).netloc}"
    seen: dict[str, tuple[str, str, str]] = {}
    for href, article_id, galley_id in VIEW_GALLEY_RE.findall(html):
        abs_view = urljoin(issue_url if "://" in href else base, href)
        download = abs_view.replace("/article/view/", "/article/download/", 1)
        # убрать хвост после galley id, если есть
        parts = download.rstrip("/").split("/")
        try:
            i = parts.index("download")
            download = "/".join(parts[: i + 3])
        except ValueError:
            pass
        key = f"{article_id}:{galley_id}"
        seen[key] = (article_id, galley_id, download)
    return [seen[k] for k in sorted(seen, key=lambda x: int(x.split(":")[0]))]


def download_pdf(
    url: str,
    out_dir: Path,
    *,
    article_id: str,
    galley_id: str,
    timeout: float = 120.0,
    force: bool = False,
) -> tuple[str, Path]:
    """Скачать PDF. Возвращает (status, path): ok|skip|fail."""
    fallback_name = f"{article_id}-{galley_id}.pdf"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            fname = parse_filename(resp.headers.get("Content-Disposition"), fallback_name)
            if not fname.lower().endswith(".pdf"):
                fname = f"{Path(fname).stem}.pdf"
            dest = out_dir / fname
            if dest.exists() and dest.stat().st_size > 0 and not force:
                return "skip", dest
            if ctype and "pdf" not in ctype and "octet-stream" not in ctype:
                # всё равно читаем — иногда отдают pdf с кривым Content-Type
                pass
            data = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"URL error for {url}: {exc.reason}") from exc

    if not data.startswith(b"%PDF"):
        raise RuntimeError(f"Not a PDF ({len(data)} bytes) from {url}")

    dest = out_dir / fname
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return "ok", dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Скачать PDF статей выпуска journals.rcsi.science (OJS) в data/input"
    )
    parser.add_argument(
        "issue_url",
        nargs="?",
        default="https://journals.rcsi.science/0015-3230/issue/view/16512",
        help="URL страницы выпуска",
    )
    parser.add_argument(
        "-o",
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT,
        help=f"Папка назначения (по умолчанию {DEFAULT_OUT})",
    )
    parser.add_argument("--force", action="store_true", help="Перезаписать существующие PDF")
    parser.add_argument("--delay", type=float, default=0.4, help="Пауза между запросами, сек")
    parser.add_argument("--dry-run", action="store_true", help="Только список ссылок")
    args = parser.parse_args(argv)

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Issue: {args.issue_url}")
    galleys = discover_galleys(args.issue_url)
    if not galleys:
        print("PDF-ссылки не найдены на странице выпуска.", file=sys.stderr)
        return 1

    print(f"Найдено статей с галереей PDF: {len(galleys)}")
    ok = skip = fail = 0
    for article_id, galley_id, url in galleys:
        print(f"  {article_id}/{galley_id} -> {url}")
        if args.dry_run:
            continue
        try:
            status, path = download_pdf(
                url,
                out_dir,
                article_id=article_id,
                galley_id=galley_id,
                force=args.force,
            )
            if status == "skip":
                skip += 1
                print(f"    skip  {path.name}")
            else:
                ok += 1
                print(f"    saved {path.name} ({path.stat().st_size} bytes)")
        except Exception as exc:  # noqa: BLE001 — отчёт по каждой статье
            fail += 1
            print(f"    FAIL  {exc}", file=sys.stderr)
        if args.delay > 0:
            time.sleep(args.delay)

    if args.dry_run:
        return 0
    print(f"Готово: saved={ok} skip={skip} fail={fail} → {out_dir}")
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
