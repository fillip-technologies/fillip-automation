"""AI provider selection, structured output and error handling (mocked HTTP)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from fillip_content.ai.base import clean_json_schema
from fillip_content.ai.claude_client import ClaudeClient
from fillip_content.ai.factory import build_ai_provider
from fillip_content.ai.gemini_client import GeminiClient
from fillip_content.ai.ollama_client import OllamaClient
from fillip_content.config.settings import Settings
from fillip_content.errors import AIProviderError, ConfigurationRequiredError
from fillip_content.schemas.common import CompanyProfile

PROFILE = CompanyProfile(
    name="Fillip Technologies",
    description="IT solutions provider.",
    categories=["Artificial Intelligence"],
    author_name="Fillip Technologies",
)


def _settings(**overrides) -> Settings:
    values = {
        "anthropic_api_key": "claude-key",
        "gemini_api_key": "gemini-key",
        "mock_cms_path": "data/mock_cms.json",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


# --------------------------------------------------------------------- factory


def test_factory_selects_each_provider() -> None:
    assert isinstance(
        build_ai_provider(_settings(ai_provider="claude")), ClaudeClient
    )
    assert isinstance(
        build_ai_provider(_settings(ai_provider="gemini")), GeminiClient
    )
    assert isinstance(
        build_ai_provider(_settings(ai_provider="ollama")), OllamaClient
    )


def test_production_requires_claude_and_rejects_gemini() -> None:
    settings = _settings(app_env="production", ai_provider="gemini")
    with pytest.raises(ConfigurationRequiredError, match="requires AI_PROVIDER=claude"):
        settings.validate_startup()
    with pytest.raises(ConfigurationRequiredError, match="requires AI_PROVIDER=claude"):
        build_ai_provider(settings)


def test_production_claude_requires_anthropic_key() -> None:
    settings = _settings(app_env="production", ai_provider="claude", anthropic_api_key="")
    with pytest.raises(ConfigurationRequiredError, match="ANTHROPIC_API_KEY"):
        settings.validate_startup()


def test_selected_provider_never_silently_falls_back() -> None:
    settings = _settings(ai_provider="gemini", gemini_api_key="")
    with pytest.raises(ConfigurationRequiredError) as exc_info:
        build_ai_provider(settings)
    message = str(exc_info.value)
    assert "GEMINI_API_KEY" in message
    assert "ANTHROPIC_API_KEY" not in message


def test_gemini_selected_without_key_does_not_build_claude() -> None:
    settings = _settings(ai_provider="gemini", gemini_api_key="")
    with pytest.raises(ConfigurationRequiredError, match="No fallback"):
        GeminiClient(settings)


# ---------------------------------------------------------------------- Gemini


def test_gemini_structured_output_auth_header_and_usage() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["api_key"] = request.headers.get("x-goog-api-key")
            captured["revision"] = request.headers.get("api-revision")
            captured["url"] = str(request.url)
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "id": "int_test",
                    "status": "completed",
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [
                                {"type": "text", "text": PROFILE.model_dump_json()}
                            ],
                        }
                    ],
                    "usage": {
                        "total_input_tokens": 80,
                        "total_output_tokens": 30,
                    },
                },
            )

        client = GeminiClient(
            _settings(ai_provider="gemini"), transport=httpx.MockTransport(handler)
        )
        try:
            result = await client.generate_json(
                prompt="company", system="system", schema=CompanyProfile
            )
        finally:
            await client.aclose()

        assert result == PROFILE
        assert captured["api_key"] == "gemini-key"
        assert captured["revision"] == "2026-05-20"
        assert captured["url"].endswith("/interactions")
        body = captured["body"]
        assert body["model"] == "gemini-3.5-flash-lite"
        assert body["input"] == "company"
        assert body["system_instruction"] == "system"
        assert body["response_format"]["type"] == "text"
        assert body["response_format"]["mime_type"] == "application/json"
        assert "schema" in body["response_format"]
        assert body["generation_config"]["thinking_level"] == "minimal"
        assert body["store"] is False
        assert client.usage.input_tokens == 80
        assert client.usage.output_tokens == 30
        assert client.usage.requests == 1

    asyncio.run(scenario())


def test_gemini_auth_error_is_friendly_and_does_not_leak_key() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": {"message": "bad key"}})

        client = GeminiClient(
            _settings(ai_provider="gemini"), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(AIProviderError) as exc_info:
                await client.generate_json(
                    prompt="company", system="system", schema=CompanyProfile
                )
        finally:
            await client.aclose()

        message = str(exc_info.value)
        assert "authentication failed" in message.lower()
        assert "gemini-key" not in message

    asyncio.run(scenario())


def test_gemini_quota_error_mentions_no_fallback() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, text="quota exceeded")

        client = GeminiClient(
            _settings(ai_provider="gemini"), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(AIProviderError, match="No fallback"):
                await client.generate_json(
                    prompt="company", system="system", schema=CompanyProfile
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_gemini_missing_model_is_explained() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"error": {"message": "model not found"}})

        client = GeminiClient(
            _settings(ai_provider="gemini"), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(AIProviderError) as exc_info:
                await client.generate_json(
                    prompt="company", system="system", schema=CompanyProfile
                )
        finally:
            await client.aclose()

        message = str(exc_info.value)
        assert "gemini-3.5-flash-lite" in message
        assert "GEMINI_MODEL" in message
        assert "No fallback" in message

    asyncio.run(scenario())


def test_gemini_malformed_json_is_reported() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [{"type": "text", "text": "not json"}],
                        }
                    ],
                },
            )

        client = GeminiClient(
            _settings(ai_provider="gemini"), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(AIProviderError, match="invalid JSON"):
                await client.generate_json(
                    prompt="company", system="system", schema=CompanyProfile
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


# ---------------------------------------------------------------------- Ollama


def test_ollama_structured_output_and_usage() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "message": {"content": PROFILE.model_dump_json()},
                    "prompt_eval_count": 50,
                    "eval_count": 20,
                },
            )

        client = OllamaClient(
            _settings(ai_provider="ollama"), transport=httpx.MockTransport(handler)
        )
        try:
            result = await client.generate_json(
                prompt="company", system="system", schema=CompanyProfile
            )
        finally:
            await client.aclose()

        assert result == PROFILE
        assert captured["body"]["format"]["type"] == "object"
        assert client.usage.input_tokens == 50
        assert client.usage.output_tokens == 20

    asyncio.run(scenario())


def test_ollama_missing_model_gives_actionable_error() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, text="model not found")

        client = OllamaClient(
            _settings(ai_provider="ollama"), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(AIProviderError, match="ollama pull"):
                await client.generate_json(
                    prompt="company", system="system", schema=CompanyProfile
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_gemini_schema_is_inlined_and_compacted() -> None:
    schema = clean_json_schema(CompanyProfile)
    assert "$defs" not in schema
    assert "$ref" not in json.dumps(schema)
    assert schema["type"] == "object"
    assert "name" in schema["properties"]


# ----------------------------------------------------------------------- Settings


def test_magnificent_configured_property_no_attribute_error() -> None:
    """Regression test for magnific_configured/magnificent_configured mismatch."""
    settings = _settings(ai_provider="claude")
    # This should not raise AttributeError
    assert settings.magnificent_configured is False
    # startup_warnings() internally accesses magnificent_configured
    warnings = settings.startup_warnings()
    assert any("Magnific" in w for w in warnings)
