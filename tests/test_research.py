"""Research provider configuration and result mapping (mocked HTTP)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError
from fillip_content.integrations.research.provider import (
    HttpResearchProvider,
    build_research_provider,
)


def test_factory_returns_none_when_not_configured() -> None:
    assert build_research_provider(Settings(research_provider="", _env_file=None)) is None


def test_factory_requires_api_url_when_provider_set() -> None:
    settings = Settings(
        research_provider="http", research_api_url="", _env_file=None
    )
    with pytest.raises(ConfigurationRequiredError, match="RESEARCH_API_URL"):
        build_research_provider(settings)


def test_provider_maps_only_valid_real_sources() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["auth"] = request.headers.get("authorization")
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Real source",
                            "url": "https://example.com/article",
                            "content": "A useful snippet.",
                            "published_date": "2026-01-01",
                        },
                        {"title": "Bad URL", "url": "javascript:alert(1)"},
                        {"title": "Duplicate", "url": "https://example.com/article"},
                        {"url": "https://missing-title.example"},
                    ]
                },
            )

        provider = HttpResearchProvider(
            name="test",
            api_url="https://search.example/api",
            api_key="secret",
            transport=httpx.MockTransport(handler),
        )
        sources = await provider.search("AI automation", max_results=5)
        assert captured["auth"] == "Bearer secret"
        assert captured["body"] == {"query": "AI automation", "max_results": 5}
        assert len(sources) == 1
        assert sources[0].title == "Real source"
        assert sources[0].snippet == "A useful snippet."
        assert sources[0].published_at == "2026-01-01"
        await provider.aclose()

    asyncio.run(scenario())
