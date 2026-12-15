"""AI provider selection. One provider per process; no silent fallback."""

from __future__ import annotations

from fillip_content.ai.base import AIProvider
from fillip_content.ai.claude_client import ClaudeClient
from fillip_content.ai.gemini_client import GeminiClient
from fillip_content.ai.ollama_client import OllamaClient
from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError


def build_ai_provider(settings: Settings) -> AIProvider:
    if settings.app_env == "production" and settings.ai_provider != "claude":
        raise ConfigurationRequiredError(
            "APP_ENV=production requires AI_PROVIDER=claude. Gemini and Ollama are "
            "development-only; no fallback provider was used."
        )

    if settings.ai_provider == "claude":
        return ClaudeClient(settings)
    if settings.ai_provider == "gemini":
        return GeminiClient(settings)
    if settings.ai_provider == "ollama":
        return OllamaClient(settings)
    raise ConfigurationRequiredError(
        f"Unsupported AI_PROVIDER='{settings.ai_provider}'. "
        "Use claude, gemini or ollama."
    )
