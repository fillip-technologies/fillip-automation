"""Analytics: post/account metrics and optional AI performance insights.

Metrics come only from each platform's own API response. When an API returns
nothing (e.g. LinkedIn member-post analytics are not publicly exposed), the
result says so in `notes` and `metrics_available=false` — values are never
invented. An empty metrics dict is therefore "unavailable", while an explicit
`{"views": 0}` is a real zero.

Real (non-simulated) metric snapshots are stored per post/account so a later
call can report changes since the previous fetch. Historical comparisons are
only produced from two actual snapshots, never fabricated. AI insights are
generated only from metrics that were actually returned.
"""

from __future__ import annotations

import json
import math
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
    """Keep finite numeric metrics only; pop the mock `simulated` marker."""
    source = raw if isinstance(raw, dict) else {}
    simulated = bool(source.get("simulated", False))
    metrics: dict[str, Any] = {}
    for key, value in source.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if isinstance(value, float) and not math.isfinite(value):
            continue
        metrics[str(key)] = value
    metrics.pop("simulated", None)
    return metrics, simulated


def _compare(
    current: dict[str, Any], previous: dict[str, Any]
) -> dict[str, Any]:
    """Return numeric deltas for metrics present in both snapshots."""
    changes: dict[str, Any] = {}
    for key, value in current.items():
        if key not in previous:
            continue
        old = previous[key]
        if isinstance(old, bool) or not isinstance(old, (int, float)):
            continue
        if isinstance(old, float) and not math.isfinite(old):
            continue
        if isinstance(value, int) and isinstance(old, int):
            changes[key] = value - old
        else:
            delta = float(value) - float(old)
            changes[key] = round(delta, 6)
    return changes


async def _comparison(
    store: SocialStore, key: str, metrics: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load the previous real snapshot (if any), then save the new one."""
    previous_metrics: dict[str, Any] = {}
    changes: dict[str, Any] = {}
    try:
        snapshot = await store.get_metric_snapshot(key)
        if snapshot and isinstance(snapshot.get("metrics"), dict):
            previous_metrics = dict(snapshot["metrics"])
            changes = _compare(metrics, previous_metrics)
        await store.save_metric_snapshot(
            key, metrics=metrics, fetched_at=utcnow(), simulated=False
        )
    except FillipError as exc:
        log.warning(
            "Could not persist analytics snapshot for %s: %s",
            key,
            type(exc).__name__,
        )
    return previous_metrics, changes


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
        previous_metrics: dict[str, Any] = {}
        metric_changes: dict[str, Any] = {}
        if metrics and not simulated:
            previous_metrics, metric_changes = await _comparison(
                self.store, f"post:{post.id}", metrics
            )
        return PostMetrics(
            post_id=post.id,
            platform=post.platform,
            external_post_id=post.external_post_id,
            url=post.url,
            metrics=metrics,
            metrics_available=bool(metrics),
            simulated=simulated,
            fetched_at=utcnow(),
            previous_metrics=previous_metrics,
            metric_changes=metric_changes,
            notes=notes,
        )

    async def get_account_metrics(self, account_id: str) -> AccountMetrics:
        account, tokens, client = await self.social.fresh_credentials(account_id)
        metrics, simulated = _clean(
            await client.fetch_account_metrics(account=account, tokens=tokens)
        )
        notes = [] if metrics else [_EMPTY_NOTE]
        previous_metrics: dict[str, Any] = {}
        metric_changes: dict[str, Any] = {}
        if metrics and not simulated:
            previous_metrics, metric_changes = await _comparison(
                self.store, f"account:{account.id}", metrics
            )
        return AccountMetrics(
            account_id=account.id,
            platform=account.platform,
            metrics=metrics,
            metrics_available=bool(metrics),
            simulated=simulated,
            fetched_at=utcnow(),
            previous_metrics=previous_metrics,
            metric_changes=metric_changes,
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
            metrics_available=result.metrics_available,
            simulated=result.simulated,
            fetched_at=result.fetched_at,
            previous_metrics=result.previous_metrics,
            metric_changes=result.metric_changes,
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
                    if result.metric_changes:
                        prompt += (
                            "\nChanges since the previous snapshot: "
                            + json.dumps(result.metric_changes, sort_keys=True)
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
