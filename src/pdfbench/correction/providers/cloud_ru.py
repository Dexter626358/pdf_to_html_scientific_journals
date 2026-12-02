"""Cloud.ru Foundation Models provider (OpenAI-compatible)."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

from pdfbench.correction.providers.base import CorrectionProvider, ProviderResult

logger = logging.getLogger(__name__)

RETRY_STATUS = {429, 502, 503}
NO_RETRY_STATUS = {401, 402, 403}


class MissingApiKeyError(RuntimeError):
    """Raised when CLOUD_RU_API_KEY (or configured env) is absent."""


class CloudRuProvider(CorrectionProvider):
    def __init__(
        self,
        *,
        api_key_env: str = "CLOUD_RU_API_KEY",
        base_url: str = "https://foundation-models.api.cloud.ru/v1",
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        client: Any | None = None,
    ) -> None:
        self.api_key_env = api_key_env
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        from pdfbench.config import load_dotenv

        load_dotenv()
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            raise MissingApiKeyError(
                f"Не задан ключ API ({self.api_key_env}).\n"
                "Варианты:\n"
                f'  1) файл .env в корне pdf-bench: {self.api_key_env}=ваш_ключ\n'
                f'  2) PowerShell: $env:{self.api_key_env} = "ваш_ключ"\n'
                "Не храните ключ в config.yaml и не коммитьте .env в git."
            )
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, base_url=self.base_url)
        return self._client

    def complete(
        self,
        *,
        system: str,
        user: str,
        model: str,
        temperature: float,
        max_completion_tokens: int,
    ) -> ProviderResult:
        client = self._ensure_client()
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return self._call_once(
                    client,
                    system=system,
                    user=user,
                    model=model,
                    temperature=temperature,
                    max_completion_tokens=max_completion_tokens,
                )
            except Exception as exc:
                last_exc = exc
                status = _http_status(exc)
                if status in NO_RETRY_STATUS:
                    raise
                if status in RETRY_STATUS or _is_transient(exc):
                    if attempt >= self.max_retries:
                        break
                    delay = self.backoff_seconds * (2**attempt)
                    logger.warning(
                        "Cloud.ru временная ошибка (status=%s), повтор через %.1fs",
                        status,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def _call_once(
        self,
        client: Any,
        *,
        system: str,
        user: str,
        model: str,
        temperature: float,
        max_completion_tokens: int,
    ) -> ProviderResult:
        kwargs: dict[str, Any] = {
            "model": model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        # Prefer max_completion_tokens; fall back to max_tokens for older SDKs.
        try:
            response = client.chat.completions.create(
                max_completion_tokens=max_completion_tokens,
                **kwargs,
            )
        except TypeError:
            response = client.chat.completions.create(
                max_tokens=max_completion_tokens,
                **kwargs,
            )

        choice = response.choices[0]
        content = choice.message.content or ""
        usage = getattr(response, "usage", None)
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        return ProviderResult(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            raw={"id": getattr(response, "id", None)},
        )


def _http_status(exc: Exception) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    if response is not None:
        value = getattr(response, "status_code", None)
        if isinstance(value, int):
            return value
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        value = body.get("status") or body.get("code")
        if isinstance(value, int):
            return value
    return None


def _is_transient(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    if any(x in name for x in ("timeout", "connection", "temporary", "ratelimit")):
        return True
    msg = str(exc).lower()
    return any(x in msg for x in ("timeout", "temporarily", "connection reset", "429"))
