"""Configurable HTTP research provider (one provider implementation in Phase 1).

Contract (documented in README): POST `RESEARCH_API_URL` with
`{"query": str, "max_results": int}` and a Bearer token. The response must be
`{"results": [...]}` or a bare list. Results may use `title`/`url` plus
`snippet`, `content` or `description`, and `published_at`/`published_date`.

Only URLs returned by the provider are ever used — nothing is fabricated.
"""

from __future__ import annotations

from typing import Any

import httpx

from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError, ProviderError
from fillip_content.schemas.common import SourceRef


class ResearchProvider:
    name: str

    async def search(self, query: str, max_results: int = 5) -> list[SourceRef]:
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


def _as_source(item: Any) -> SourceRef | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("title") or item.get("name") or "").strip()
    url = str(item.get("url") or item.get("link") or "").strip()
    if not title or not url:
        return None
    snippet = (
        item.get("snippet")
        or item.get("content")
        or item.get("description")
        or item.get("text")
    )
    published = item.get("published_at") or item.get("published_date")
    try:
        return SourceRef(
            title=title[:300],
            url=url,
            published_at=str(published) if published else None,
            snippet=str(snippet)[:800] if snippet else None,
        )
    except ValueError:
        return None


class HttpResearchProvider(ResearchProvider):
    """Generic JSON search provider with bearer authentication."""

    def __init__(
        self,
        *,
        name: str,
        api_url: str,
        api_key: str = "",
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name or "http"
        self._api_url = api_url
        self._api_key = api_key
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def search(self, query: str, max_results: int = 5) -> list[SourceRef]:
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = await self._client.post(
                self._api_url,
                json={"query": query, "max_results": max_results},
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Research provider '{self.name}' request failed: "
                f"{type(exc).__name__}. Check RESEARCH_API_URL and network access."
            ) from exc

        if response.status_code in (401, 403):
            raise ProviderError(
                f"Research provider '{self.name}' rejected the API key "
                f"(HTTP {response.status_code}). Check RESEARCH_API_KEY."
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"Research provider '{self.name}' returned HTTP "
                f"{response.status_code}: {response.text[:200]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"Research provider '{self.name}' returned non-JSON content."
            ) from exc

        if isinstance(payload, dict):
            raw = payload.get("results")
            if raw is None and isinstance(payload.get("data"), list):
                raw = payload["data"]
        else:
            raw = payload
        if not isinstance(raw, list):
            raise ProviderError(
                f"Research provider '{self.name}' response must contain a 'results' "
                "list (or be a JSON list)."
            )

        sources: list[SourceRef] = []
        seen: set[str] = set()
        for item in raw:
            source = _as_source(item)
            if source and source.url not in seen:
                seen.add(source.url)
                sources.append(source)
            if len(sources) >= max(1, min(max_results, 10)):
                break
        return sources

    async def aclose(self) -> None:
        await self._client.aclose()


def build_research_provider(settings: Settings) -> ResearchProvider | None:
    if not settings.research_provider:
        return None
    if not settings.research_api_url:
        raise ConfigurationRequiredError(
            "RESEARCH_PROVIDER is set but RESEARCH_API_URL is missing."
        )
    return HttpResearchProvider(
        name=settings.research_provider,
        api_url=settings.research_api_url,
        api_key=settings.research_api_key.get_secret_value(),
        timeout=settings.research_timeout_seconds,
    )
