"""Topic research orchestration with explicit provenance labelling."""

from __future__ import annotations

from collections.abc import Callable

from fillip_content.ai.base import AIProvider
from fillip_content.ai.prompts import research as research_prompt
from fillip_content.config.settings import Settings
from fillip_content.errors import ContentValidationError
from fillip_content.integrations.research.provider import ResearchProvider
from fillip_content.schemas.common import ResearchInsights, SourceRef, TopicResearch
from fillip_content.utils.logging import get_logger

log = get_logger("research")

AIFactory = Callable[[], AIProvider]


class ResearchService:
    def __init__(
        self,
        settings: Settings,
        claude_factory: AIFactory,
        provider: ResearchProvider | None = None,
    ) -> None:
        self.settings = settings
        self._claude_factory = claude_factory
        self.provider = provider
        self._cache: dict[tuple[str, int], TopicResearch] = {}

    async def research_topic(
        self,
        topic: str,
        *,
        max_sources: int = 5,
        language: str | None = None,
        refresh: bool = False,
    ) -> TopicResearch:
        topic = (topic or "").strip()
        if not topic:
            raise ContentValidationError("A blog topic is required for research.")

        max_sources = max(1, min(int(max_sources), 10))
        cache_key = (topic.lower(), max_sources)
        if not refresh and cache_key in self._cache:
            return self._cache[cache_key]

        language = language or self.settings.default_language
        sources: list[SourceRef] = []
        provider_name: str | None = None

        if self.provider is not None:
            provider_name = self.provider.name
            sources = await self.provider.search(topic, max_sources)
            if sources:
                log.info("Research provider returned %d source(s)", len(sources))

        prompt = research_prompt.build_prompt(
            topic=topic,
            company_name=self.settings.company_name,
            categories=self.settings.category_list,
            sources=sources,
            language=language,
        )
        claude = self._claude_factory()
        insights = await claude.generate_json(
            prompt=prompt,
            system=research_prompt.SYSTEM,
            schema=ResearchInsights,
            max_tokens=min(self.settings.anthropic_max_tokens, 2000),
        )

        if sources:
            source_type = "web_research"
            note = (
                f"Research summarised from {len(sources)} source(s) returned by the "
                f"configured provider '{provider_name}'."
            )
        elif self.provider is not None:
            source_type = "model_generated_background_knowledge"
            note = (
                f"The configured provider '{provider_name}' returned no usable "
                "sources. This research is model-generated background knowledge; "
                "no URLs or citations were invented."
            )
        else:
            source_type = "model_generated_background_knowledge"
            note = (
                "No live research provider is configured. This research is "
                "model-generated background knowledge; no URLs or citations were "
                "invented. Set RESEARCH_PROVIDER and RESEARCH_API_URL for web research."
            )

        result = TopicResearch(
            topic=topic,
            summary=insights.summary,
            key_points=insights.key_points,
            search_intent=insights.search_intent,
            related_questions=insights.related_questions,
            sources=sources,
            source_type=source_type,
            research_configured=self.provider is not None and bool(sources),
            provider=provider_name,
            note=note,
        )
        self._cache[cache_key] = result
        return result
