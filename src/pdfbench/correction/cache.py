"""Disk cache for correction API responses (no secrets)."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def make_cache_key(
    *,
    model: str,
    prompt_version: str,
    previous_text: str,
    target_text: str,
    next_text: str,
) -> str:
    payload = "\n".join(
        [
            model,
            prompt_version,
            previous_text or "",
            target_text or "",
            next_text or "",
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class CorrectionCache:
    def __init__(self, root: Path, *, enabled: bool = True) -> None:
        self.root = Path(root)
        self.enabled = enabled
        if self.enabled:
            self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        path = self._path(key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            logger.warning("Повреждён кэш коррекции: %s", path.name)
            return None
        if not isinstance(data, dict):
            return None
        return data

    def set(self, key: str, value: dict[str, Any]) -> None:
        if not self.enabled:
            return
        # Never persist secrets.
        safe = {k: v for k, v in value.items() if k.lower() not in {"api_key", "authorization"}}
        path = self._path(key)
        path.write_text(
            json.dumps(safe, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
