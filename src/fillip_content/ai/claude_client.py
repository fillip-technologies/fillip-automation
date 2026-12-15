"""Anthropic Claude implementation (production provider)."""

from __future__ import annotations

from typing import Any

from fillip_content.ai.base import AIProvider, ModelT, TokenUsage  # noqa: F401
from fillip_content.config.settings import Settings
from fillip_content.errors import ClaudeError, ConfigurationRequiredError


def _describe_error(exc: Exception) -> str:
    """Friendly error text. Never include headers or credentials."""
    name = type(exc).__name__
    status = getattr(exc, "status_code", None)
    if name in {"AuthenticationError", "PermissionDeniedError"} or status in (401, 403):
        return (
            "Anthropic authentication failed. Check ANTHROPIC_API_KEY and account "
            "access. The API key was not logged."
        )
    if name == "RateLimitError" or status == 429:
        return "Anthropic rate limit reached. Retry shortly or lower request volume."
    if name in {"APITimeoutError", "TimeoutError"}:
        return "Anthropic request timed out. Increase ANTHROPIC_TIMEOUT_SECONDS or retry."
    if name in {"APIConnectionError", "ConnectError"}:
        return "Could not connect to the Anthropic API. Check network access and retry."
    if status == 400:
        return f"Anthropic rejected the request: {str(exc)[:300]}"
    if status and status >= 500:
        return f"Anthropic service error (HTTP {status}). Retry later."
    return f"Claude request failed ({name}): {str(exc)[:300]}"


class ClaudeClient(AIProvider):
    """Thin wrapper around AsyncAnthropic with Pydantic structured output."""

    provider_name = "claude"

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        super().__init__()
        self.settings = settings
        self.model = settings.anthropic_model
        self._client = client
        if self._client is None:
            api_key = settings.anthropic_api_key.get_secret_value().strip()
            if not api_key:
                raise ConfigurationRequiredError(
                    "AI_PROVIDER=claude requires ANTHROPIC_API_KEY. Set it in .env "
                    "to enable AI research, generation, SEO and editorial review. "
                    "No fallback provider was used."
                )
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(
                api_key=api_key,
                timeout=settings.anthropic_timeout_seconds,
                max_retries=2,
            )

    async def generate_json(
        self,
        *,
        prompt: str,
        system: str,
        schema: type[ModelT],
        max_tokens: int | None = None,
    ) -> ModelT:
        """Call Claude once and return a validated Pydantic model."""
        try:
            response = await self._client.messages.parse(
                model=self.settings.anthropic_model,
                max_tokens=max_tokens or self.settings.anthropic_max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=schema,
                timeout=self.settings.anthropic_timeout_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - normalised for MCP clients
            raise ClaudeError(_describe_error(exc)) from exc

        usage = getattr(response, "usage", None)
        if usage is not None:
            self._record_usage(
                schema.__name__,
                getattr(usage, "input_tokens", 0),
                getattr(usage, "output_tokens", 0),
            )

        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            raise ClaudeError(
                f"Claude did not return valid structured output for {schema.__name__}. "
                "Retry or adjust the prompt."
            )
        if isinstance(parsed, schema):
            return parsed
        if isinstance(parsed, dict):
            try:
                return schema.model_validate(parsed)
            except Exception as exc:  # noqa: BLE001
                raise ClaudeError(
                    f"Claude returned malformed {schema.__name__}: {str(exc)[:300]}"
                ) from exc
        raise ClaudeError(
            f"Claude returned an unexpected response type for {schema.__name__}."
        )

    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            await close()
