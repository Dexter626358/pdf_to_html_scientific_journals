"""Correction LLM providers."""

from __future__ import annotations

from typing import Any

from pdfbench.correction.providers.base import CorrectionProvider, ProviderResult
from pdfbench.correction.providers.cloud_ru import CloudRuProvider, MissingApiKeyError


def get_provider(name: str, config: dict[str, Any]) -> CorrectionProvider:
    key = (name or "cloud_ru").strip().lower()
    if key in {"cloud_ru", "cloudru", "cloud"}:
        return CloudRuProvider(
            api_key_env=str(config.get("api_key_env") or "CLOUD_RU_API_KEY"),
            base_url=str(
                config.get("base_url")
                or "https://foundation-models.api.cloud.ru/v1"
            ),
        )
    raise KeyError(f"Unknown correction provider: {name!r}")


__all__ = [
    "CloudRuProvider",
    "CorrectionProvider",
    "MissingApiKeyError",
    "ProviderResult",
    "get_provider",
]
