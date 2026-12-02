"""Estimate Cloud.ru Foundation Models spend from token usage."""

from __future__ import annotations

import math
from typing import Any

# Defaults: Cloud.ru Evolution Foundation Models, gpt-oss-120b (с НДС), ₽ / 1M tokens.
# Источник: https://cloud.ru/documents/tariffs/evolution/foundation-models
DEFAULT_INPUT_PER_MILLION = 15.86
DEFAULT_OUTPUT_PER_MILLION = 61.00


def _ceil_kopeck(amount: float) -> float:
    """Cloud.ru rounds each side up to the nearest kopeck."""
    return math.ceil(amount * 100.0 - 1e-12) / 100.0


def estimate_cost(
    prompt_tokens: int,
    completion_tokens: int,
    *,
    input_per_million: float = DEFAULT_INPUT_PER_MILLION,
    output_per_million: float = DEFAULT_OUTPUT_PER_MILLION,
    currency: str = "RUB",
) -> dict[str, Any]:
    """Return cost breakdown in rubles for billed (non-cached) tokens."""
    prompt_tokens = max(0, int(prompt_tokens))
    completion_tokens = max(0, int(completion_tokens))
    input_raw = (prompt_tokens / 1_000_000.0) * float(input_per_million)
    output_raw = (completion_tokens / 1_000_000.0) * float(output_per_million)
    input_rub = _ceil_kopeck(input_raw) if prompt_tokens else 0.0
    output_rub = _ceil_kopeck(output_raw) if completion_tokens else 0.0
    total_rub = _ceil_kopeck(input_rub + output_rub)
    return {
        "currency": currency,
        "input_tokens": prompt_tokens,
        "output_tokens": completion_tokens,
        "input_per_million": float(input_per_million),
        "output_per_million": float(output_per_million),
        "input_rub": round(input_rub, 2),
        "output_rub": round(output_rub, 2),
        "total_rub": round(total_rub, 2),
        "note": (
            "Оценка по тарифу Cloud.ru (₽/1M токенов, с НДС); "
            "каждая сторона округлена вверх до копейки. "
            "Кэшированные запросы в сумму не входят."
        ),
    }


def format_cost_line(cost: dict[str, Any] | None) -> str:
    if not cost:
        return "стоимость: н/д"
    return (
        f"стоимость ≈ {cost.get('total_rub', 0):.2f} {cost.get('currency', 'RUB')} "
        f"(вход {cost.get('input_rub', 0):.2f} + выход {cost.get('output_rub', 0):.2f})"
    )
