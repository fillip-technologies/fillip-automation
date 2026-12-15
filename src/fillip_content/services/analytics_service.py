"""Analytics: post/account metrics and optional AI performance insights.

Metrics come only from each platform's own API response. When an API returns
nothing (e.g. LinkedIn member-post analytics are not publicly exposed), the
result says so in `notes` — values are never invented. AI insights are
generated only from metrics that were actually returned.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fillip_content.ai.base import AIProvider
from fillip_content.errors import FillipError
from fillip_content.integrations.social.store import SocialStore
from fillip_content.schemas.analytics import (
    AccountMetrics,
    PerformanceInsight,
    PerformanceSummary,
    PostMetrics,
)
from fillip_content.schemas.social import utcnow
from fillip_content.services.social_service import SocialService
from fillip_content.utils.logging import get_logger

log = get_logger("analytics_service")

_EMPTY_NOTE = (
    "The platform API returned no metrics for this item; no values were invented."
)


def _clean(raw: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    metrics = {
        str(key): value
        for key, value in (raw or {}).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    simulated = bool(metrics.pop("simulated", 0))
    return metrics, simulated


class AnalyticsService:
    def __init__(
        self,
        store: SocialStore,
        social: SocialService,
        ai_factory: Callable[[], AIProvider],
    ) -> None:
        self.store = store
        self.social = social
        self._ai_factory = ai_factory

    async def get_post_metrics(self, post_id: str) -> PostMetrics:
        post = await self.store.get_post(post_id)
        notes: list[str] = []
        metrics: dict[str, Any] = {}
        simulated = post.simulated
        if post.external_post_id:
            _account, tokens, client = await self.social.fresh_credentials(
                post.account_id
            )
            metrics, client_simulated = _clean(
                await client.fetch_post_metrics(
                    account=_account,
                    tokens=tokens,
                    external_post_id=post.external_post_id,
                )
            )
            simulated = simulated or client_simulated
        else:
            notes.append("This post has no platform id yet, so no metrics exist.")
        if not metrics:
            notes.append(_EMPTY_NOTE)
        return PostMetrics(
            post_id=post.id,
            platform=post.platform,
            external_post_id=post.external_post_id,
            url=post.url,
            metrics=metrics,
            simulated=simulated,
            fetched_at=utcnow(),
            notes=notes,
        )

    async def get_account_metrics(self, account_id: str) -> AccountMetrics:
        account, tokens, client = await self.social.fresh_credentials(account_id)
        metrics, simulated = _clean(
            await client.fetch_account_metrics(account=account, tokens=tokens)
        )
        notes = [] if metrics else [_EMPTY_NOTE]
        return AccountMetrics(
            account_id=account.id,
            platform=account.platform,
            metrics=metrics,
            simulated=simulated,
            fetched_at=utcnow(),
            notes=notes,
        )

    async def summarise_post_performance(
        self, post_id: str, *, include_insights: bool = False
    ) -> PerformanceSummary:
        result = await self.get_post_metrics(post_id)
        summary = PerformanceSummary(
            post_id=result.post_id,
            platform=result.platform,
            external_post_id=result.external_post_id,
            url=result.url,
            metrics=result.metrics,
            simulated=result.simulated,
            fetched_at=result.fetched_at,
            notes=list(result.notes),
        )
        if include_insights:
            if not result.metrics:
                summary.notes.append(
                    "AI insights were not generated because no metrics were returned."
                )
            else:
                try:
                    prompt = (
                        "Summarise this social post performance using ONLY the "
                        "metrics provided. Do not invent numbers.\n"
                        f"Platform: {result.platform}\n"
                        f"Metrics: {json.dumps(result.metrics, sort_keys=True)}"
                    )
                    summary.insights = await self._ai_factory().generate_json(
                        prompt=prompt,
                        system=(
                            "You analyse social media performance from supplied "
                            "metrics only. Return only structured data."
                        ),
                        schema=PerformanceInsight,
                        max_tokens=400,
                    )
                except FillipError as exc:
                    summary.notes.append(f"AI insights unavailable: {exc}")
                    log.warning("Performance insight failed for %s: %s", post_id, exc)
        return summary
