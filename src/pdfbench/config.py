"""Load and resolve project configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def load_dotenv(path: Path | str | None = None) -> bool:
    """Load ``.env`` from project root into ``os.environ`` (no overwrite)."""
    env_path = Path(path) if path else ROOT / ".env"
    if not env_path.is_file():
        return False
    try:
        from dotenv import load_dotenv as _load

        return bool(_load(env_path, override=False))
    except ImportError:
        # Minimal fallback without python-dotenv.
        import os

        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if key and key not in os.environ:
                os.environ[key] = value
        return True


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    load_dotenv()
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    with cfg_path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    paths = data.setdefault("paths", {})
    for key in ("input_dir", "output_dir", "log_file"):
        if key in paths:
            p = Path(paths[key])
            if not p.is_absolute():
                paths[key] = str((ROOT / p).resolve())
    return data


def resolve_device(requested: str) -> str:
    req = (requested or "auto").lower()
    if req in {"cpu", "cuda"}:
        return req
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"
