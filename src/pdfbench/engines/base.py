"""Abstract engine interface."""

from __future__ import annotations

import abc
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Result:
    status: str  # ok | error
    elapsed_sec: float
    files: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    page_count: int | None = None
    device: str | None = None
    engine_version: str | None = None

    def write_meta(self, out_dir: Path, extra: dict[str, Any] | None = None) -> Path:
        path = out_dir / "meta.json"
        meta: dict[str, Any] = {}
        if path.exists():
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        meta.update(
            {
                "status": self.status,
                "elapsed_sec": round(self.elapsed_sec, 4),
                "page_count": self.page_count,
                "device": self.device,
                "engine_version": self.engine_version,
                "error": self.error,
                "files": self.files,
            }
        )
        if extra:
            meta.update(extra)
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


class Engine(abc.ABC):
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self._loaded = False

    @property
    @abc.abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @abc.abstractmethod
    def load(self) -> None:
        """Lazy-load models once per process."""

    @abc.abstractmethod
    def convert(self, pdf_path: Path, out_dir: Path) -> Result:
        raise NotImplementedError

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.load()
            self._loaded = True

    def timed_convert(self, pdf_path: Path, out_dir: Path) -> Result:
        out_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        try:
            self.ensure_loaded()
            result = self.convert(pdf_path, out_dir)
            if result.elapsed_sec <= 0:
                result.elapsed_sec = time.perf_counter() - t0
            # Re-write meta after timing (engines often write meta before return).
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
