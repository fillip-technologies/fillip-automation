"""Optional local Ollama implementation (no API cost, no credentials)."""

from __future__ import annotations

from typing import Any

import httpx

from fillip_content.ai.base import AIProvider, clean_json_schema, parse_json_text
from fillip_content.config.settings import Settings
from fillip_content.errors import AIProviderError


class OllamaClient(AIProvider):
    provider_name = "ollama"

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__()
        self.model = settings.ollama_model
        self._base_url = settings.ollama_base_url.rstrip("/")
        self._endpoint = f"{self._base_url}/api/chat"
        self._client = client or httpx.AsyncClient(
            timeout=settings.ollama_timeout_seconds, transport=transport
        )

    async def generate_json(
        self,
        *,
        prompt: str,
        system: str,
        schema,
        max_tokens: int | None = None,
    ):
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "format": clean_json_schema(schema),
            "options": {
                "temperature": 0.2,
                "num_predict": int(max_tokens or 4096),
            },
        }
        try:
            response = await self._client.post(self._endpoint, json=body)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Ollama request timed out. Increase OLLAMA_TIMEOUT_SECONDS or retry."
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Could not connect to Ollama at {self._base_url}. "
                f"Is it running? ({type(exc).__name__})"
            ) from exc

        if response.status_code == 404:
            raise AIProviderError(
                f"Ollama model '{self.model}' is not available. Run: ollama pull {self.model}"
            )
        if response.status_code >= 400:
            raise AIProviderError(
                f"Ollama returned HTTP {response.status_code}: {response.text[:300]}"
            )

        try:
            payload: dict[str, Any] = response.json()
        except ValueError as exc:
            raise AIProviderError("Ollama returned a non-JSON HTTP response.") from exc

        message = payload.get("message") or {}
        text = str(message.get("content") or "").strip()
        if not text:
            raise AIProviderError("Ollama returned no message content.")

        try:
            parsed = parse_json_text(text)
        except ValueError as exc:
            raise AIProviderError(
                f"Ollama returned invalid JSON for {schema.__name__}: {str(exc)[:200]}"
            ) from exc
        try:
            result = schema.model_validate(parsed)
        except Exception as exc:  # pydantic ValidationError
            raise AIProviderError(
                f"Ollama returned malformed {schema.__name__}: {str(exc)[:300]}"
            ) from exc

        self._record_usage(
            schema.__name__,
            payload.get("prompt_eval_count", 0),
            payload.get("eval_count", 0),
        )
        return result

    async def aclose(self) -> None:
        await self._client.aclose()
