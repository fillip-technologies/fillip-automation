"""Google Gemini implementation (development, free tier).

Uses the Interactions API directly through HTTPX — no extra SDK dependency. The
API key is sent in the `x-goog-api-key` header, never in the URL/query string.
"""

from __future__ import annotations

from typing import Any

import httpx

from fillip_content.ai.base import AIProvider, clean_json_schema, parse_json_text
from fillip_content.config.settings import Settings
from fillip_content.errors import AIProviderError, ConfigurationRequiredError


# Pins the Interactions API request/response shape used below.
_API_REVISION = "2026-05-20"


def _describe_error(status_code: int, body: str, model: str) -> str:
    if status_code in (401, 403):
        return (
            "Gemini authentication failed. Check GEMINI_API_KEY and API access. "
            "The API key was not logged."
        )
    if status_code == 404:
        return (
            f"Gemini model '{model}' was not found (HTTP 404). Set GEMINI_MODEL to "
            "a model supported by the Interactions API, such as "
            "'gemini-3.5-flash-lite'. No fallback provider was used."
        )
    if status_code == 429:
        return (
            "Gemini rate limit/quota reached on the current plan. Retry later or "
            "reduce request volume. No fallback provider was used."
        )
    if status_code == 400:
        return f"Gemini rejected the request: {body[:300]}"
    if status_code >= 500:
        return f"Gemini service error (HTTP {status_code}). Retry later."
    return f"Gemini request failed (HTTP {status_code}): {body[:300]}"


class GeminiClient(AIProvider):
    provider_name = "gemini"

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__()
        api_key = settings.gemini_api_key.get_secret_value().strip()
        if not api_key:
            raise ConfigurationRequiredError(
                "AI_PROVIDER=gemini requires GEMINI_API_KEY. No fallback provider "
                "was used."
            )
        self._api_key = api_key
        self.model = settings.gemini_model.removeprefix("models/")
        self._endpoint = f"{settings.gemini_base_url.rstrip('/')}/interactions"
        self._client = client or httpx.AsyncClient(
            timeout=settings.gemini_timeout_seconds, transport=transport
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
            "input": prompt,
            "system_instruction": system,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": clean_json_schema(schema),
            },
            "generation_config": {
                "max_output_tokens": int(max_tokens or 4096),
                "temperature": 0.2,
                "thinking_level": "minimal",
            },
            # Stateless: this project keeps its own caches and never needs the
            # server-side interaction history.
            "store": False,
        }
        try:
            response = await self._client.post(
                self._endpoint,
                json=body,
                headers={
                    "x-goog-api-key": self._api_key,
                    "Content-Type": "application/json",
                    "Api-Revision": _API_REVISION,
                },
            )
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Gemini request timed out. Increase GEMINI_TIMEOUT_SECONDS or retry."
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Could not connect to the Gemini API: {type(exc).__name__}."
            ) from exc

        if response.status_code >= 400:
            raise AIProviderError(
                _describe_error(response.status_code, response.text, self.model)
            )

        try:
            payload: dict[str, Any] = response.json()
        except ValueError as exc:
            raise AIProviderError("Gemini returned a non-JSON HTTP response.") from exc

        status = str(payload.get("status") or "")
        if status == "failed":
            errors = payload.get("errors") or []
            details = "; ".join(
                str(error.get("message") or error)
                for error in errors
                if isinstance(error, dict)
            )
            raise AIProviderError(
                "Gemini interaction failed"
                + (f": {details[:300]}" if details else ".")
            )

        # Interactions API responses contain an execution timeline. The final
        # answer is the text content of the model_output step(s).
        texts: list[str] = []
        for step in payload.get("steps") or []:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            for item in step.get("content") or []:
                if (
                    isinstance(item, dict)
                    and item.get("type") == "text"
                    and item.get("text")
                ):
                    texts.append(str(item["text"]))
        text = "".join(texts).strip() or str(payload.get("output_text") or "").strip()
        if not text:
            finish = status or "unknown"
            raise AIProviderError(
                f"Gemini returned no text for the interaction (status: {finish})."
            )

        try:
            parsed = parse_json_text(text)
        except ValueError as exc:
            raise AIProviderError(
                f"Gemini returned invalid JSON for {schema.__name__}: {str(exc)[:200]}"
            ) from exc
        try:
            result = schema.model_validate(parsed)
        except Exception as exc:  # pydantic ValidationError
            raise AIProviderError(
                f"Gemini returned malformed {schema.__name__}: {str(exc)[:300]}"
            ) from exc

        usage = payload.get("usage") or {}
        self._record_usage(
            schema.__name__,
            usage.get("total_input_tokens", 0),
            usage.get("total_output_tokens", 0),
        )
        return result

    async def aclose(self) -> None:
        await self._client.aclose()
