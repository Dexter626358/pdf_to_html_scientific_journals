"""Abstract LLM provider for paragraph correction."""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProviderResult:
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class CorrectionProvider(abc.ABC):
    @abc.abstractmethod
    def complete(
        self,
        *,
        system: str,
        user: str,
        model: str,
        temperature: float,
        max_completion_tokens: int,
    ) -> ProviderResult:
        raise NotImplementedError
