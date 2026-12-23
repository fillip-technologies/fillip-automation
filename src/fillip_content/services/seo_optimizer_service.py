"""AI SEO Optimizer for existing CMS blogs.

Safety properties:
* Only existing blogs (drafts and published posts) from the configured CMS are
  read through :class:`BlogService`; no new CMS client or scheduler is created.
* Deterministic audits reuse ``SeoService.audit``; keyword research and metadata
  helpers reuse ``SeoService`` and the configured AI provider.
* Optimization runs are persisted in :class:`SeoOptimizerStore` and processed by
  a single lazy asyncio worker owned by this service (closed with the runtime).
* Optimization never publishes anything and never changes an existing slug or
  URL. A slug suggestion is advisory only.
* Saving as a new draft creates an unpublished CMS draft and leaves the original
  post untouched. Updating the existing post requires explicit confirmation,
  re-reads the post to detect concurrent edits and always preserves its slug.
* Scores are deterministic checklist indicators and are never presented as
  ranking guarantees.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from fillip_content.ai.base import AIProvider
from fillip_content.ai.prompts import seo_optimizer as optimizer_prompt
from fillip_content.config.settings import Settings
from fillip_content.errors import (
    CMSConflictError,
    CMSNotFoundError,
    ContentValidationError,
    FillipError,
)
from fillip_content.integrations.storage.seo_optimizer import SeoOptimizerStore
from fillip_content.schemas.blog import (
    Blog,
    BlogInput,
    BlogPatch,
    BlogStatus,
    BlogSummary,
    FAQItem,
    slugify,
)
from fillip_content.schemas.seo import KeywordResearch, SeoAudit
from fillip_content.schemas.seo_optimizer import (
    OPTIMIZER_DISCLAIMER,
    InternalLinkSuggestion,
    OptimizationRecordStatus,
    SeoAuditBasis,
    SeoAuditResult,
    SeoBulkAuditItem,
    SeoBulkAuditResult,
    SeoBulkOptimizeResult,
    SeoFieldChange,
    SeoOptimizationComparison,
    SeoOptimizationDraft,
    SeoOptimizationRecord,
    SeoOptimizationRecordView,
    SeoOptimizedBlog,
    SeoOptimizerBlogDetail,
    SeoOptimizerBlogItem,
    SeoOptimizerBlogList,
    SeoSaveResult,
)
from fillip_content.schemas.social import utcnow
from fillip_content.services.blog_service import BlogService
from fillip_content.services.seo_service import SeoService
from fillip_content.utils.logging import get_logger
from fillip_content.utils.text import fit_text, sanitize_markdown, word_count

log = get_logger("seo_optimizer")

_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*```")
_FAQ_HEADING_RE = re.compile(
    r"(^|\n)#{1,3}\s+.*(faq|frequently asked)", re.IGNORECASE
)
_YEAR_RE = re.compile(r"\b(20[0-2]\d)\b")
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "what",
        "when",
        "where",
        "which",
        "why",
        "with",
        "your",
        "you",
        "best",
        "guide",
        "vs",
        "versus",
    }
)


# --------------------------------------------------------------------- helpers


def _normalize_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+\s*", " ", (value or "").lower()).strip()


def _tokens(value: str) -> set[str]:
    return {
        token
        for token in _normalize_text(value).split()
        if token and token not in _STOPWORDS
    }


def _dedupe(values: list[str], limit: int) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for value in values or []:
        cleaned = str(value or "").strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            items.append(cleaned)
        if len(items) >= limit:
            break
    return items


def _parse_keywords(value: str) -> list[str]:
    parts = re.split(r"[,;\n]+", value or "")
    seen: set[str] = set()
    keywords: list[str] = []
    for part in parts:
        cleaned = part.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            keywords.append(cleaned)
    return keywords


def _parse_headings(body: str) -> list[str]:
    headings: list[str] = []
    in_fence = False
    for line in (body or "").splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADING_RE.match(line.strip())
        if match:
            headings.append(match.group(2).strip())
    return headings


def _norm_dt(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _blog_input(blog: Blog, *, focus_keyword: str = "") -> BlogInput:
    """Build a validated ``BlogInput`` from a CMS blog, deriving keywords."""
    raw_keywords = _parse_keywords(blog.seo_keywords)
    focus = (blog.focus_keyword or "").strip()
    secondary = _dedupe(list(blog.secondary_keywords or []), 8)
    if not focus and raw_keywords:
        focus = raw_keywords[0]
    if not secondary and raw_keywords:
        secondary = [
            keyword
            for keyword in raw_keywords
            if keyword.lower() != focus.lower()
        ][:8]
    if focus_keyword.strip():
        focus = focus_keyword.strip()
    if not secondary:
        secondary = [
            tag
            for tag in blog.tags
            if tag.strip() and tag.strip().lower() != focus.lower()
        ][:5]
    data = {
        field: getattr(blog, field)
        for field in BlogInput.model_fields
        if hasattr(blog, field)
    }
    data["focus_keyword"] = focus
    data["secondary_keywords"] = secondary
    return BlogInput.model_validate(data)


def _blog_summary(blog: Blog) -> BlogSummary:
    return BlogSummary(
        id=blog.id,
        title=blog.title,
        slug=blog.slug,
        status=blog.status,
        category=blog.category,
        published_at=blog.published_at,
        updated_at=blog.updated_at,
        created_at=blog.created_at,
        url=blog.url,
        simulated=blog.simulated,
    )


def _status_value(status: str | None) -> BlogStatus | None:
    if status in ("draft", "published", "publishing", "failed"):
        return status  # type: ignore[return-value]
    return None


class SeoOptimizerService:
    def __init__(
        self,
        settings: Settings,
        store: SeoOptimizerStore,
        blog_service: BlogService,
        seo_service: SeoService,
        ai_factory: Callable[[], AIProvider],
    ) -> None:
        self.settings = settings
        self.store = store
        self.blog_service = blog_service
        self.seo_service = seo_service
        self._ai_factory = ai_factory
        self._locks: dict[str, asyncio.Lock] = {}
        self._worker_task: asyncio.Task | None = None
        self._worker_loop_obj: asyncio.AbstractEventLoop | None = None
        self._wake = asyncio.Event()
        self._closed = False
        self._recovered = False

    # ------------------------------------------------------------- lifecycle

    async def aclose(self) -> None:
        self._closed = True
        task = self._worker_task
        self._worker_task = None
        if task is not None and not task.done():
            try:
                task.cancel()
                await task
            except asyncio.CancelledError:
                pass
            except RuntimeError:
                # Task belonged to a different/closed event loop.
                pass
            except Exception:  # noqa: BLE001 - best effort shutdown
                pass

    def _on_worker_done(self, task: asyncio.Task) -> None:
        if self._worker_task is task:
            self._worker_task = None
        if task.cancelled():
            return
        try:
            exc = task.exception()
        except Exception:  # noqa: BLE001 - task already finished
            return
        if exc is not None:
            log.warning("SEO optimizer worker stopped unexpectedly: %s", exc)

    def _ensure_worker(self) -> None:
        if self._closed:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._worker_task is not None and not self._worker_task.done():
            if self._worker_loop_obj is loop:
                return
            if (
                self._worker_loop_obj is not None
                and not self._worker_loop_obj.is_closed()
            ):
                return
        self._wake = asyncio.Event()
        self._worker_loop_obj = loop
        task = loop.create_task(self._worker_loop())
        self._worker_task = task
        task.add_done_callback(self._on_worker_done)

    def _notify_worker(self) -> None:
        try:
            self._wake.set()
        except RuntimeError:
            pass

    async def _resume_if_pending(self) -> None:
        try:
            queued = await self.store.list_records(status="queued", limit=1)
        except Exception:  # noqa: BLE001 - resuming is best effort
            return
        if queued:
            self._ensure_worker()
            self._notify_worker()

    async def _recover_stale_running(self) -> None:
        """Re-queue records left in ``running`` by a previous process."""
        try:
            stale = await self.store.list_records(status="running", limit=500)
        except Exception:  # noqa: BLE001 - best effort recovery
            return
        for record in stale:
            try:
                await self.store.mutate_record(
                    record.id, self._reset_for_retry
                )
            except Exception:  # noqa: BLE001 - leave record for manual retry
                log.warning(
                    "Could not re-queue interrupted SEO optimization %s",
                    record.id,
                )

    async def _worker_loop(self) -> None:
        try:
            if not self._recovered:
                self._recovered = True
                await self._recover_stale_running()
            while not self._closed:
                record: SeoOptimizationRecord | None = None
                try:
                    record = await self.store.claim_next_queued()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - keep worker alive
                    log.exception("SEO optimizer worker failed to claim a job")
                if record is not None:
                    try:
                        await self._process_record(record)
                    except asyncio.CancelledError:
                        raise
                    except Exception:  # noqa: BLE001 - keep draining queue
                        log.exception(
                            "SEO optimizer worker failed on record %s",
                            record.id,
                        )
                    continue
                # Clear the wake flag, then re-check to avoid a lost wake-up.
                self._wake.clear()
                has_queued = False
                try:
                    has_queued = bool(
                        await self.store.list_records(status="queued", limit=1)
                    )
                except Exception:  # noqa: BLE001 - retry after timeout
                    has_queued = False
                if has_queued:
                    continue
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise

    async def wait_for_idle(self, *, timeout: float = 60.0) -> None:
        """Wait until no queued or running optimization records remain."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.1, float(timeout))
        while True:
            queued = await self.store.list_records(status="queued", limit=500)
            running = await self.store.list_records(status="running", limit=500)
            if queued and not running:
                self._ensure_worker()
                self._notify_worker()
            if not queued and not running:
                return
            if loop.time() >= deadline:
                raise TimeoutError(
                    "Timed out waiting for the SEO optimizer queue to finish."
                )
            await asyncio.sleep(0.02)

    def _lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    # ------------------------------------------------------------ safe errors

    def _safe_error_message(self, exc: BaseException) -> str:
        message = str(exc).strip() or type(exc).__name__
        for name in Settings.model_fields:
            value = getattr(self.settings, name, None)
            if value is None or not hasattr(value, "get_secret_value"):
                continue
            try:
                secret = value.get_secret_value()
            except Exception:  # noqa: BLE001
                continue
            if secret and len(secret) >= 4:
                message = message.replace(secret, "***")
        return message[:600]

    @staticmethod
    def _error_code(exc: BaseException) -> str:
        if isinstance(exc, CMSNotFoundError):
            return "not_found"
        if isinstance(exc, CMSConflictError):
            return "conflict"
        if isinstance(exc, ContentValidationError):
            return "validation_error"
        name = type(exc).__name__
        mapping = {
            "AIProviderError": "ai_provider_error",
            "ClaudeError": "ai_provider_error",
            "ProviderError": "provider_error",
            "CMSAuthError": "cms_auth_error",
            "CMSValidationError": "cms_validation_error",
            "CMSRateLimitError": "rate_limited",
            "CMSRequestError": "cms_request_error",
            "ConfigurationRequiredError": "configuration_required",
            "StorageError": "storage_error",
        }
        return mapping.get(name, name or "error")

    # ------------------------------------------------------------- CMS helpers

    async def _safe_get_blog(self, blog_id: str) -> Blog | None:
        if not blog_id:
            return None
        try:
            return await self.blog_service.get_blog(blog_id)
        except Exception:  # noqa: BLE001 - best effort read for display
            return None

    async def _fetch_summaries(
        self, *, status: BlogStatus | None = None, max_items: int = 500
    ) -> list[BlogSummary]:
        collected: list[BlogSummary] = []
        offset = 0
        page_size = 100
        while len(collected) < max_items:
            limit = min(page_size, max_items - len(collected))
            listing = await self.blog_service.list_blogs(
                status=status, limit=limit, offset=offset
            )
            items = list(listing.items)
            if not items:
                break
            collected.extend(items)
            if len(collected) >= int(listing.total or 0):
                break
            offset += len(items)
        return collected[:max_items]

    async def _safe_summaries(self) -> list[BlogSummary]:
        try:
            return await self._fetch_summaries()
        except Exception:  # noqa: BLE001 - context is best effort
            log.warning("Could not list CMS blogs for SEO context", exc_info=True)
            return []

    def _related_posts(
        self, blog: Blog, summaries: list[BlogSummary], *, limit: int = 3
    ) -> list[BlogSummary]:
        seed = " ".join(
            [
                blog.title or "",
                blog.focus_keyword or "",
                " ".join(blog.secondary_keywords or []),
                blog.category or "",
            ]
        )
        tokens = _tokens(seed)
        if not tokens:
            return []
        scored: list[tuple[int, BlogSummary]] = []
        for other in summaries:
            if other.id == blog.id or not other.title:
                continue
            other_tokens = _tokens(f"{other.title} {other.category}")
            overlap = len(tokens & other_tokens)
            if overlap <= 0:
                continue
            score = overlap * 2 + (1 if other.status == "published" else 0)
            scored.append((score, other))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [other for _, other in scored[:limit]]

    def _find_duplicates(
        self, blog: Blog, summaries: list[BlogSummary]
    ) -> list[BlogSummary]:
        title = _normalize_text(blog.title)
        tokens = _tokens(blog.title)
        duplicates: list[BlogSummary] = []
        for other in summaries:
            if other.id == blog.id:
                continue
            other_title = _normalize_text(other.title)
            if not other_title:
                continue
            duplicate = False
            if title and (
                title == other_title
                or (blog.slug and other.slug and blog.slug == other.slug)
            ):
                duplicate = True
            else:
                other_tokens = _tokens(other.title)
                union = tokens | other_tokens
                if union and len(tokens & other_tokens) / len(union) >= 0.75:
                    duplicate = True
            if duplicate:
                duplicates.append(other)
        return duplicates

    def _existing_posts_payload(
        self,
        summaries: list[BlogSummary],
        *,
        exclude_id: str,
        limit: int = 25,
    ) -> list[dict[str, str]]:
        payload: list[dict[str, str]] = []
        for summary in summaries:
            if summary.id == exclude_id:
                continue
            url = summary.url or (
                f"/blog/{summary.slug}" if summary.slug else f"/blog/{summary.id}"
            )
            payload.append(
                {
                    "id": summary.id,
                    "title": summary.title,
                    "slug": summary.slug,
                    "url": url,
                    "status": summary.status,
                    "category": summary.category,
                }
            )
            if len(payload) >= limit:
                break
        return payload

    # --------------------------------------------------------- audit building

    def _build_audit(
        self,
        blog: Blog,
        *,
        summaries: list[BlogSummary],
        focus_keyword: str = "",
    ) -> SeoAudit:
        """Deterministic audit (same score/checks as ``SeoService.audit``)."""
        candidate = _blog_input(blog, focus_keyword=focus_keyword)
        base = SeoService.audit(candidate)
        issues = list(base.issues)
        suggestions = list(base.suggestions)
        focus = (candidate.focus_keyword or "").strip()
        focus_lower = focus.lower()
        body = blog.body_markdown or ""
        words = word_count(body)

        if (blog.featured_image or "").strip() and not (blog.alt_text or "").strip():
            issues.append("Featured image is missing alt text.")
            suggestions.append("Add descriptive alt text for the featured image.")
        missing_inline_alt = sum(
            1 for match in _MD_IMAGE_RE.finditer(body) if not match.group(1).strip()
        )
        if missing_inline_alt:
            issues.append(
                f"{missing_inline_alt} inline image(s) are missing alt text."
            )

        if not (blog.excerpt or "").strip():
            suggestions.append(
                "Add a concise excerpt for blog cards and social previews."
            )
        if not (blog.og_title or "").strip() or not (blog.og_description or "").strip():
            suggestions.append(
                "Add Open Graph title and description for better social previews."
            )

        headings = _parse_headings(body)
        if focus_lower:
            occurrences = body.lower().count(focus_lower)
            density = (
                occurrences * len(focus_lower.split()) / max(words, 1)
            ) * 100
            if occurrences == 0:
                issues.append(
                    f"Focus keyword '{focus}' does not appear in the article body."
                )
                suggestions.append(
                    "Use the focus keyword naturally in the opening section and "
                    "at least one H2 heading."
                )
            elif density > 3.5:
                issues.append(
                    f"Focus keyword density is about {density:.1f}%; reduce "
                    "repetition to avoid keyword stuffing."
                )
                suggestions.append(
                    "Replace repeated focus-keyword mentions with natural variants."
                )
            if not any(focus_lower in heading.lower() for heading in headings):
                suggestions.append(
                    "Include the focus keyword naturally in at least one H2 heading."
                )
        else:
            issues.append("No focus keyword is stored for this post.")
            suggestions.append("Choose one realistic focus keyword before optimizing.")

        if not (blog.secondary_keywords or _parse_keywords(blog.seo_keywords)):
            suggestions.append("Add 2-4 secondary keywords or natural variants.")
        if not _FAQ_HEADING_RE.search(body):
            suggestions.append(
                "Consider adding an FAQ section answering real customer questions."
            )

        current_year = utcnow().year
        outdated = sorted(
            {
                int(match.group(0))
                for match in _YEAR_RE.finditer(body)
                if int(match.group(0)) <= current_year - 2
            }
        )
        if outdated:
            suggestions.append(
                "Review dated references ("
                + ", ".join(str(year) for year in outdated[:3])
                + ") and update anything that is no longer current."
            )

        core_benchmark = self._find_duplicates(blog, summaries)
        for other in core_benchmark:
            issues.append(f"Possible duplicate topic: '{other.title}'.")
        if core_benchmark:
            suggestions.append(
                "Differentiate this article or consolidate it with the similar post."
            )
        for related in self._related_posts(blog, summaries):
            if related.slug:
                suggestions.append(
                    f"Consider linking to related post '{related.title}' "
                    f"(/blog/{related.slug})."
                )

        return SeoAudit(
            score=base.score,
            issues=list(dict.fromkeys(issues)),
            suggestions=list(dict.fromkeys(suggestions)),
            checks=dict(base.checks),
        )

    # ------------------------------------------------------ optimization logic

    async def _research_keywords_for(
        self, blog: Blog, focus_keyword: str
    ) -> KeywordResearch:
        language = self.settings.default_language or "en"
        requested = (focus_keyword or "").strip()
        research = await self.seo_service.research_keywords(
            blog.title,
            explicit_primary=requested,
            language=language,
        )
        if requested and research.primary_keyword != requested:
            research = research.model_copy(update={"primary_keyword": requested})
        return research

    def _append_missing_faq(self, body: str, faq: list[FAQItem]) -> str:
        if not faq:
            return body
        lowered = body.lower()
        missing = [
            item
            for item in faq
            if item.question.strip().lower() not in lowered
        ]
        if not missing:
            return body
        text = body.rstrip()
        if not _FAQ_HEADING_RE.search(text):
            text += "\n\n## Frequently Asked Questions"
        for item in missing:
            text += (
                f"\n\n### {item.question.strip()}\n\n{item.answer.strip()}"
            )
        return text

    def _computed_changes(
        self, original: Blog, optimized: SeoOptimizedBlog
    ) -> list[str]:
        changes: list[str] = []
        pairs = [
            ("title", original.title, optimized.title, "Updated the article title."),
            (
                "meta_title",
                original.meta_title,
                optimized.meta_title,
                "Updated the meta title.",
            ),
            (
                "meta_description",
                original.meta_description,
                optimized.meta_description,
                "Updated the meta description.",
            ),
            ("excerpt", original.excerpt, optimized.excerpt, "Updated the excerpt."),
            (
                "focus_keyword",
                original.focus_keyword or _blog_input(original).focus_keyword,
                optimized.focus_keyword,
                "Updated the focus keyword.",
            ),
            (
                "body_markdown",
                original.body_markdown,
                optimized.body_markdown,
                "Improved the article content and headings.",
            ),
            (
                "alt_text",
                original.alt_text,
                optimized.alt_text,
                "Added or improved image alt text.",
            ),
        ]
        for _, before, after, message in pairs:
            if (before or "").strip() != (after or "").strip():
                changes.append(message)
        if (original.tags or []) != (optimized.tags or []):
            changes.append("Updated article tags.")
        if (original.secondary_keywords or []) != (
            optimized.secondary_keywords or []
        ):
            changes.append("Updated secondary keywords.")
        return changes or ["Refreshed SEO fields; no body changes were proposed."]

    def _normalize_draft(
        self,
        raw: SeoOptimizationDraft,
        *,
        blog: Blog,
        research: KeywordResearch,
        existing_posts: list[dict[str, str]],
        focus_override: str = "",
    ) -> tuple[SeoOptimizedBlog, list[str]]:
        draft = (
            raw
            if isinstance(raw, SeoOptimizationDraft)
            else SeoOptimizationDraft.model_validate(raw)
        )
        notes: list[str] = []

        title = " ".join((draft.title or "").split())[:200] or blog.title
        base_input = _blog_input(blog)

        focus_keyword = (
            (draft.focus_keyword or "").strip()
            or (focus_override or "").strip()
            or (research.primary_keyword or "").strip()
            or base_input.focus_keyword
        )[:200]
        secondary_source = (
            list(draft.secondary_keywords)
            or list(research.secondary_keywords)
            or list(base_input.secondary_keywords)
        )
        secondary_keywords = [
            keyword
            for keyword in _dedupe(secondary_source, 12)
            if keyword.lower() != focus_keyword.lower()
        ][:8]

        meta_title = fit_text(
            (draft.meta_title or "").strip()
            or (blog.meta_title or "").strip()
            or title,
            60,
        )
        meta_description = fit_text(
            (draft.meta_description or "").strip()
            or (blog.meta_description or "").strip()
            or (draft.excerpt or "").strip()
            or (blog.excerpt or "").strip(),
            155,
        )
        excerpt = fit_text(
            (draft.excerpt or "").strip()
            or (blog.excerpt or "").strip()
            or meta_description,
            300,
        )
        tags = _dedupe(list(draft.tags) or list(blog.tags), 6)
        alt_text = (
            (draft.image_alt_text or "").strip() or (blog.alt_text or "").strip()
        )[:300]

        faq = [
            FAQItem(
                question=item.question.strip(),
                answer=item.answer.strip(),
            )
            for item in list(draft.faq or [])[:8]
            if item.question.strip() and item.answer.strip()
        ]
        if (draft.body_markdown or "").strip():
            body = sanitize_markdown(draft.body_markdown.strip())
        else:
            body = blog.body_markdown or ""
        body = self._append_missing_faq(body, faq)

        headings = _dedupe(list(draft.headings or []), 20)
        if not headings:
            headings = _dedupe(_parse_headings(body), 20)

        slug_suggestion = (
            slugify(draft.slug_suggestion) if (draft.slug_suggestion or "").strip() else ""
        )
        if slug_suggestion and slug_suggestion == slugify(blog.slug):
            slug_suggestion = ""
        if slug_suggestion:
            notes.append(
                "A different slug was suggested; it is advisory only. The "
                "existing slug and URL are always preserved."
            )

        # Only keep internal links that match an existing CMS post exactly.
        lookup: dict[str, dict[str, str]] = {}
        for post in existing_posts:
            for key in ("id", "slug", "title", "url"):
                value = (post.get(key) or "").strip().lower()
                if value:
                    lookup[value] = post
        linked: list[InternalLinkSuggestion] = []
        dropped = 0
        seen_targets: set[str] = set()
        for suggestion in list(draft.internal_link_suggestions or []):
            target: dict[str, str] | None = None
            for key in (
                suggestion.target_blog_id,
                suggestion.target_slug,
                suggestion.target_title,
            ):
                normalized = (key or "").strip().lower()
                if normalized and normalized in lookup:
                    target = lookup[normalized]
                    break
            if target is None:
                dropped += 1
                continue
            target_id = (target.get("id") or "").strip()
            if not target_id or target_id == blog.id or target_id in seen_targets:
                dropped += 1
                continue
            seen_targets.add(target_id)
            anchor = (
                (suggestion.anchor_text or "").strip()
                or (target.get("title") or "").strip()
            )[:200]
            reason = (
                (suggestion.reason or "").strip()
                or "Related existing post on the same website."
            )[:300]
            linked.append(
                InternalLinkSuggestion(
                    anchor_text=anchor,
                    target_blog_id=target_id,
                    target_slug=(target.get("slug") or "").strip(),
                    target_title=(target.get("title") or "").strip(),
                    reason=reason,
                    verified=True,
                )
            )
            if len(linked) >= 5:
                break
        if dropped:
            notes.append(
                f"Dropped {dropped} internal link suggestion(s) that did not "
                "match an existing CMS post."
            )

        if (blog.status or "") == "published":
            notes.append(
                "This post is already published. Saving as a new draft does "
                "not change it; updating it requires explicit confirmation. "
                "Nothing is published automatically."
            )

        content_gaps = _dedupe(list(draft.content_gaps or []), 15)
        outdated_sections = _dedupe(list(draft.outdated_sections or []), 15)
        change_summary = _dedupe(list(draft.change_summary or []), 15)

        optimized = SeoOptimizedBlog(
            title=title,
            slug=blog.slug,
            slug_suggestion=slug_suggestion,
            excerpt=excerpt,
            body_markdown=body,
            meta_title=meta_title,
            meta_description=meta_description,
            focus_keyword=focus_keyword,
            secondary_keywords=secondary_keywords,
            tags=tags,
            alt_text=alt_text,
            headings=headings,
            content_gaps=content_gaps,
            internal_link_suggestions=linked,
            faq=faq,
            outdated_sections=outdated_sections,
            change_summary=change_summary,
            notes=_dedupe(notes, 15),
        )
        if not optimized.change_summary:
            optimized.change_summary = self._computed_changes(blog, optimized)
        return optimized, notes

    def _optimized_fields(
        self, blog: Blog, optimized: SeoOptimizedBlog
    ) -> dict[str, Any]:
        """CMS-updatable fields that differ from ``blog`` (never slug/status)."""
        fields: dict[str, Any] = {}

        def set_if(field: str, value: Any, current: Any) -> None:
            if value != current:
                fields[field] = value

        if optimized.title.strip():
            set_if("title", optimized.title.strip()[:200], blog.title)
        if optimized.excerpt.strip():
            set_if("excerpt", fit_text(optimized.excerpt, 300), blog.excerpt)
        if optimized.body_markdown.strip():
            set_if(
                "body_markdown",
                optimized.body_markdown,
                blog.body_markdown,
            )
        if optimized.meta_title.strip():
            set_if(
                "meta_title",
                fit_text(optimized.meta_title, 60),
                blog.meta_title,
            )
        if optimized.meta_description.strip():
            set_if(
                "meta_description",
                fit_text(optimized.meta_description, 155),
                blog.meta_description,
            )
        new_focus = optimized.focus_keyword.strip()
        if new_focus:
            set_if("focus_keyword", new_focus[:200], blog.focus_keyword)
        if optimized.secondary_keywords:
            set_if(
                "secondary_keywords",
                _dedupe(optimized.secondary_keywords, 8),
                list(blog.secondary_keywords or []),
            )
        if optimized.tags:
            set_if("tags", _dedupe(optimized.tags, 6), list(blog.tags or []))
        if optimized.alt_text.strip():
            set_if("alt_text", optimized.alt_text.strip()[:300], blog.alt_text)

        derived_input = _blog_input(blog)
        effective_focus = new_focus or derived_input.focus_keyword
        effective_secondary = (
            _dedupe(optimized.secondary_keywords, 8)
            if optimized.secondary_keywords
            else derived_input.secondary_keywords
        )
        if (
            effective_focus
            or effective_secondary
        ) and (
            new_focus != (blog.focus_keyword or "")
            or effective_secondary != list(blog.secondary_keywords or [])
        ):
            keywords_str = ", ".join(
                _dedupe([effective_focus, *effective_secondary], 12)
            )
            if keywords_str and keywords_str != (blog.seo_keywords or ""):
                fields["seo_keywords"] = keywords_str
        return fields

    def _preview_blog(self, blog: Blog, optimized: SeoOptimizedBlog) -> Blog:
        return blog.model_copy(
            update=self._optimized_fields(blog, optimized)
        )

    async def _set_progress(
        self, record: SeoOptimizationRecord, stage: str, progress: int
    ) -> None:
        record.stage = stage
        record.progress = max(0, min(100, int(progress)))
        record.updated_at = utcnow()
        await self.store.save_record(record)

    async def _run_record(self, record: SeoOptimizationRecord) -> None:
        await self._set_progress(record, "fetching", 10)
        blog = await self.blog_service.get_blog(record.blog_id)
        record.original = blog.model_copy(deep=True)
        record.blog_title = blog.title
        record.source_status = blog.status
        record.slug_before = blog.slug
        record.slug_after = blog.slug
        record.url_before = blog.url
        record.url_after = blog.url
        record.slug_preserved = True
        record.url_changed = False
        record.original_preserved = True
        record.saved_mode = ""
        record.saved_blog_id = ""
        record.saved_blog_url = ""
        record.saved_at = None
        await self.store.save_record(record)

        requested = (record.focus_keyword_requested or "").strip()
        await self._set_progress(record, "researching", 25)
        research = await self._research_keywords_for(blog, requested)

        summaries = await self._safe_summaries()
        other_summaries = [s for s in summaries if s.id != blog.id]
        if not any(s.id == blog.id for s in summaries):
            summaries = [*summaries, _blog_summary(blog)]

        baseline_focus = requested or research.primary_keyword.strip()
        await self._set_progress(record, "auditing", 40)
        record.audit_before = self._build_audit(
            blog,
            summaries=other_summaries,
            focus_keyword=baseline_focus,
        )
        await self.store.save_record(record)

        existing_payload = self._existing_posts_payload(
            summaries, exclude_id=blog.id
        )
        blog_payload = {
            "id": blog.id,
            "title": blog.title,
            "slug": blog.slug,
            "url": blog.url,
            "status": blog.status,
            "category": blog.category,
            "excerpt": blog.excerpt,
            "body_markdown": (blog.body_markdown or "")[:16000],
            "tags": list(blog.tags or []),
            "meta_title": blog.meta_title,
            "meta_description": blog.meta_description,
            "focus_keyword": blog.focus_keyword,
            "secondary_keywords": list(blog.secondary_keywords or []),
            "seo_keywords": blog.seo_keywords,
            "existing_headings": _parse_headings(blog.body_markdown or ""),
            "alt_text": blog.alt_text,
            "featured_image": blog.featured_image,
        }
        prompt = optimizer_prompt.build_prompt(
            blog_json=json.dumps(blog_payload, ensure_ascii=False),
            keywords_json=json.dumps(
                research.model_dump(mode="json"), ensure_ascii=False
            ),
            existing_posts_json=json.dumps(
                existing_payload, ensure_ascii=False
            ),
            language=self.settings.default_language or "en",
            company_name=self.settings.company_name,
            focus_keyword_override=requested,
        )

        await self._set_progress(record, "optimizing", 60)
        provider = self._ai_factory()
        raw = await provider.generate_json(
            prompt=prompt,
            system=optimizer_prompt.SYSTEM,
            schema=SeoOptimizationDraft,
            max_tokens=min(int(self.settings.anthropic_max_tokens or 4096), 6000),
        )

        await self._set_progress(record, "comparing", 85)
        optimized, _notes = self._normalize_draft(
            raw,
            blog=blog,
            research=research,
            existing_posts=existing_payload,
            focus_override=requested,
        )
        preview = self._preview_blog(blog, optimized)
        audit_after = self._build_audit(
            preview,
            summaries=other_summaries,
            focus_keyword=optimized.focus_keyword,
        )
        record.optimized = optimized
        record.audit_after = audit_after
        record.slug_preserved = True
        record.url_changed = False

    async def _process_record(
        self, record: SeoOptimizationRecord
    ) -> SeoOptimizationRecord:
        try:
            await self._run_record(record)
            record.status = "completed"
            record.stage = "completed"
            record.progress = 100
            record.error = ""
            record.error_code = ""
            record.finished_at = utcnow()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - persist failure for review/retry
            message = self._safe_error_message(exc)
            record.status = "failed"
            record.stage = "failed"
            record.error = message
            record.error_code = self._error_code(exc)
            record.finished_at = utcnow()
            if isinstance(exc, FillipError):
                log.warning(
                    "SEO optimization %s failed: %s", record.id, message
                )
            else:
                log.exception(
                    "SEO optimization %s failed unexpectedly", record.id
                )
        record.updated_at = utcnow()
        await self.store.save_record(record)
        return record

    async def _require_record(self, record_id: str) -> SeoOptimizationRecord:
        record = await self.store.get_record(record_id)
        if record is None:
            raise CMSNotFoundError(
                f"SEO optimization record '{record_id}' was not found."
            )
        return record

    def _reset_for_retry(self, record: SeoOptimizationRecord) -> None:
        record.status = "queued"
        record.stage = "queued"
        record.progress = 0
        record.error = ""
        record.error_code = ""
        record.optimized = None
        record.audit_before = None
        record.audit_after = None
        record.saved_mode = ""
        record.saved_blog_id = ""
        record.saved_blog_url = ""
        record.saved_at = None
        record.started_at = None
        record.finished_at = None
        record.slug_preserved = True
        record.url_changed = False
        record.original_preserved = True
        record.updated_at = utcnow()

    async def _wait_for_record(
        self, record_id: str, *, timeout: float = 60.0
    ) -> SeoOptimizationRecord:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.1, float(timeout))
        while True:
            record = await self._require_record(record_id)
            if record.status not in ("queued", "running"):
                return record
            if loop.time() >= deadline:
                return record
            await asyncio.sleep(0.02)

    # ----------------------------------------------------------- queue + start

    async def _create_queued_record(
        self,
        blog_id: str,
        *,
        focus_keyword: str = "",
        idempotency_key: str = "",
    ) -> tuple[SeoOptimizationRecord, bool]:
        blog = await self.blog_service.get_blog(blog_id)
        now = utcnow()
        record = SeoOptimizationRecord(
            id=f"seo_{uuid.uuid4().hex[:12]}",
            blog_id=blog.id,
            blog_title=blog.title,
            source_status=blog.status,
            status="queued",
            stage="queued",
            progress=0,
            original=blog,
            focus_keyword_requested=(focus_keyword or "").strip()[:200],
            idempotency_key=(idempotency_key or "").strip()[:200],
            slug_before=blog.slug,
            slug_after=blog.slug,
            url_before=blog.url,
            url_after=blog.url,
            slug_preserved=True,
            url_changed=False,
            original_preserved=True,
            created_at=now,
            updated_at=now,
        )
        stored, created = await self.store.create_record(record)
        if not created and stored.blog_id != blog.id:
            raise ContentValidationError(
                "This idempotency_key was already used for a different blog."
            )
        return stored, created

    async def optimize_blog(
        self,
        blog_id: str,
        *,
        focus_keyword: str = "",
        idempotency_key: str = "",
        background: bool = True,
    ) -> SeoOptimizationRecord:
        cleaned_id = (blog_id or "").strip()
        if not cleaned_id:
            raise ContentValidationError("A blog_id is required.")
        record, created = await self._create_queued_record(
            cleaned_id,
            focus_keyword=focus_keyword,
            idempotency_key=idempotency_key,
        )
        if not created:
            if background:
                self._ensure_worker()
                self._notify_worker()
                return record
            if record.status in ("queued", "running"):
                self._ensure_worker()
                self._notify_worker()
                return await self._wait_for_record(record.id)
            return record
        if background:
            self._ensure_worker()
            self._notify_worker()
            return record
        claimed = await self.store.claim_record(record.id)
        if claimed is not None:
            return await self._process_record(claimed)
        self._ensure_worker()
        self._notify_worker()
        return await self._wait_for_record(record.id)

    async def bulk_optimize(
        self,
        blog_ids: list[str],
        *,
        focus_keyword: str = "",
        idempotency_key: str = "",
    ) -> SeoBulkOptimizeResult:
        cleaned = list(
            dict.fromkeys(
                str(bid).strip() for bid in blog_ids if str(bid or "").strip()
            )
        )
        if not cleaned:
            raise ContentValidationError("Select at least one blog to optimize.")
        if len(cleaned) > 50:
            raise ContentValidationError(
                "Bulk optimization is limited to 50 blogs at a time."
            )
        base_key = (idempotency_key or "").strip()[:120]
        focus = (focus_keyword or "").strip()[:200]
        records: list[SeoOptimizationRecord] = []
        created_count = 0
        queued_count = 0
        error_count = 0
        for bid in cleaned:
            per_key = f"{base_key}:{bid}"[:200] if base_key else ""
            try:
                record, created = await self._create_queued_record(
                    bid,
                    focus_keyword=focus,
                    idempotency_key=per_key,
                )
                records.append(record)
                if created:
                    created_count += 1
                    queued_count += 1
                elif record.status == "queued":
                    queued_count += 1
            except Exception as exc:  # noqa: BLE001 - persist per-blog failure
                error_count += 1
                now = utcnow()
                failed = SeoOptimizationRecord(
                    id=f"seo_{uuid.uuid4().hex[:12]}",
                    blog_id=bid,
                    status="failed",
                    stage="failed",
                    progress=0,
                    focus_keyword_requested=focus,
                    idempotency_key=per_key,
                    error=self._safe_error_message(exc),
                    error_code=self._error_code(exc),
                    attempts=0,
                    created_at=now,
                    updated_at=now,
                    finished_at=now,
                    slug_preserved=True,
                    url_changed=False,
                    original_preserved=True,
                )
                stored, created_failed = await self.store.create_record(failed)
                if not created_failed and stored.blog_id != bid:
                    failed.idempotency_key = ""
                    stored, created_failed = await self.store.create_record(failed)
                if created_failed:
                    created_count += 1
                records.append(stored)
        if queued_count:
            self._ensure_worker()
            self._notify_worker()
        if error_count:
            message = (
                f"Queued {queued_count} of {len(cleaned)} blog(s) for "
                f"optimization; {error_count} could not be started. Review "
                "failed records and retry when ready."
            )
        else:
            message = (
                f"Queued {queued_count} of {len(cleaned)} blog(s) for "
                "optimization. Progress is saved; review every result before "
                "saving anything."
            )
        return SeoBulkOptimizeResult(
            records=records,
            total=len(records),
            created=created_count,
            message=message,
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    async def retry_record(
        self, record_id: str, *, background: bool = True
    ) -> SeoOptimizationRecord:
        record = await self._require_record(record_id)
        if record.status != "failed":
            raise ContentValidationError(
                "Only failed SEO optimizations can be retried. Start a new "
                "optimization for other records."
            )
        self._reset_for_retry(record)
        await self.store.save_record(record)
        if background:
            self._ensure_worker()
            self._notify_worker()
            return record
        claimed = await self.store.claim_record(record.id)
        if claimed is not None:
            return await self._process_record(claimed)
        self._ensure_worker()
        self._notify_worker()
        return await self._wait_for_record(record.id)

    async def retry_failed(
        self, *, background: bool = True
    ) -> list[SeoOptimizationRecord]:
        failed = await self.store.list_records(status="failed", limit=500)
        if not failed:
            return []
        reset_records: list[SeoOptimizationRecord] = []
        for record in failed:
            self._reset_for_retry(record)
            await self.store.save_record(record)
            reset_records.append(record)
        if background:
            self._ensure_worker()
            self._notify_worker()
            return reset_records
        results: list[SeoOptimizationRecord] = []
        for record in reset_records:
            claimed = await self.store.claim_record(record.id)
            if claimed is not None:
                results.append(await self._process_record(claimed))
            else:
                self._ensure_worker()
                self._notify_worker()
                results.append(await self._wait_for_record(record.id))
        return results

    # ------------------------------------------------------------------ reads

    async def list_blogs(
        self,
        *,
        status: str | None = None,
        q: str = "",
        limit: int = 20,
        offset: int = 0,
    ) -> SeoOptimizerBlogList:
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        status_value = (status or "").strip().lower()
        cms_status = (
            _status_value(status_value)
            if status_value in ("draft", "published")
            else None
        )
        summaries = await self._fetch_summaries(status=cms_status)
        if status_value == "unpublished":
            summaries = [
                summary
                for summary in summaries
                if summary.status != "published"
            ]
        query = (q or "").strip().lower()
        if query:
            summaries = [
                summary
                for summary in summaries
                if query
                in " ".join(
                    [
                        summary.title or "",
                        summary.slug or "",
                        summary.category or "",
                        summary.id or "",
                    ]
                ).lower()
            ]
        total = len(summaries)
        window = summaries[offset : offset + limit]
        latest_by_blog: dict[str, SeoOptimizationRecord] = {}
        try:
            all_records = await self.store.list_records(limit=1000)
        except Exception:  # noqa: BLE001 - listing should still work
            all_records = []
        for record in all_records:
            latest_by_blog.setdefault(record.blog_id, record)

        blogs: list[Blog | None] = []
        if window:
            fetched = await asyncio.gather(
                *(self.blog_service.get_blog(summary.id) for summary in window),
                return_exceptions=True,
            )
            for item in fetched:
                blogs.append(item if isinstance(item, Blog) else None)
        items: list[SeoOptimizerBlogItem] = []
        for summary, blog in zip(window, blogs):
            if blog is not None:
                derived = _blog_input(blog)
                items.append(
                    SeoOptimizerBlogItem(
                        id=blog.id,
                        title=blog.title,
                        slug=blog.slug,
                        status=blog.status,
                        category=blog.category,
                        url=blog.url,
                        simulated=blog.simulated,
                        focus_keyword=derived.focus_keyword,
                        meta_title=blog.meta_title,
                        meta_description=blog.meta_description,
                        published_at=blog.published_at,
                        updated_at=blog.updated_at,
                        created_at=blog.created_at,
                        latest_record=latest_by_blog.get(blog.id),
                    )
                )
            else:
                items.append(
                    SeoOptimizerBlogItem(
                        id=summary.id,
                        title=summary.title,
                        slug=summary.slug,
                        status=summary.status,
                        category=summary.category,
                        url=summary.url,
                        simulated=summary.simulated,
                        published_at=summary.published_at,
                        updated_at=summary.updated_at,
                        created_at=summary.created_at,
                        latest_record=latest_by_blog.get(summary.id),
                    )
                )
        return SeoOptimizerBlogList(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    async def get_blog_detail(self, blog_id: str) -> SeoOptimizerBlogDetail:
        blog = await self.blog_service.get_blog(blog_id)
        summaries = [s for s in await self._safe_summaries() if s.id != blog.id]
        audit = self._build_audit(blog, summaries=summaries)
        history = await self.store.list_records(blog_id=blog.id, limit=20)
        await self._resume_if_pending()
        return SeoOptimizerBlogDetail(
            blog=blog,
            audit=audit,
            audit_basis=SeoAuditBasis(),
            latest_record=history[0] if history else None,
            history=history,
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    async def audit_blog(self, blog_id: str) -> SeoAuditResult:
        blog = await self.blog_service.get_blog(blog_id)
        summaries = [s for s in await self._safe_summaries() if s.id != blog.id]
        audit = self._build_audit(blog, summaries=summaries)
        return SeoAuditResult(
            blog_id=blog.id,
            audit=audit,
            audit_basis=SeoAuditBasis(),
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    async def bulk_audit(self, blog_ids: list[str]) -> SeoBulkAuditResult:
        cleaned = list(
            dict.fromkeys(
                str(bid).strip() for bid in blog_ids if str(bid or "").strip()
            )
        )
        if not cleaned:
            raise ContentValidationError("Select at least one blog to audit.")
        if len(cleaned) > 100:
            raise ContentValidationError(
                "Bulk audit is limited to 100 blogs at a time."
            )
        all_summaries = await self._safe_summaries()
        by_id = {summary.id: summary for summary in all_summaries}
        items: list[SeoBulkAuditItem] = []
        for blog_id in cleaned:
            try:
                blog = await self.blog_service.get_blog(blog_id)
                others = [s for s in all_summaries if s.id != blog.id]
                audit = self._build_audit(blog, summaries=others)
                items.append(
                    SeoBulkAuditItem(
                        blog_id=blog.id, title=blog.title, audit=audit
                    )
                )
            except Exception as exc:  # noqa: BLE001 - per-item failure
                summary = by_id.get(blog_id)
                items.append(
                    SeoBulkAuditItem(
                        blog_id=blog_id,
                        title=summary.title if summary else "",
                        audit=None,
                        error=self._safe_error_message(exc),
                    )
                )
        return SeoBulkAuditResult(
            items=items,
            total=len(items),
            audit_basis=SeoAuditBasis(),
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    async def list_records(
        self,
        *,
        blog_id: str = "",
        status: OptimizationRecordStatus | None = None,
        limit: int = 100,
    ) -> list[SeoOptimizationRecord]:
        cleaned_status: OptimizationRecordStatus | None = (
            status
            if status
            in (
                "queued",
                "running",
                "completed",
                "failed",
                "saved_draft",
                "updated",
            )
            else None
        )
        items = await self.store.list_records(
            blog_id=(blog_id or "").strip(),
            status=cleaned_status,
            limit=max(1, min(int(limit), 500)),
        )
        await self._resume_if_pending()
        return items

    def _comparison(
        self, record: SeoOptimizationRecord
    ) -> SeoOptimizationComparison | None:
        original = record.original
        optimized = record.optimized
        if original is None or optimized is None:
            return None
        changes: list[SeoFieldChange] = []

        def add(field: str, label: str, before: str, after: str) -> None:
            before_text = before or ""
            after_text = after or ""
            changes.append(
                SeoFieldChange(
                    field=field,
                    label=label,
                    before=before_text,
                    after=after_text,
                    changed=before_text.strip() != after_text.strip(),
                )
            )

        derived = _blog_input(original)
        slug_before = record.slug_before or original.slug
        slug_after = record.slug_after or slug_before
        add("slug", "Slug (preserved)", slug_before, slug_after)
        add("title", "Title", original.title, optimized.title)
        add("meta_title", "Meta title", original.meta_title, optimized.meta_title)
        add(
            "meta_description",
            "Meta description",
            original.meta_description,
            optimized.meta_description,
        )
        add("excerpt", "Excerpt", original.excerpt, optimized.excerpt)
        add(
            "focus_keyword",
            "Focus keyword",
            derived.focus_keyword,
            optimized.focus_keyword,
        )
        add(
            "secondary_keywords",
            "Secondary keywords",
            ", ".join(derived.secondary_keywords),
            ", ".join(optimized.secondary_keywords),
        )
        add(
            "tags",
            "Tags",
            ", ".join(original.tags or []),
            ", ".join(optimized.tags or []),
        )
        add(
            "body_markdown",
            "Article body",
            original.body_markdown,
            optimized.body_markdown,
        )
        slug_before = record.slug_before or original.slug or ""
        slug_after = record.slug_after or slug_before
        changes.append(
            SeoFieldChange(
                field="slug",
                label="Slug",
                before=slug_before,
                after=slug_after,
                changed=slug_before != slug_after,
            )
        )
        add(
            "headings",
            "Headings",
            "\n".join(_parse_headings(original.body_markdown or "")),
            "\n".join(optimized.headings or []),
        )
        add("alt_text", "Image alt text", original.alt_text, optimized.alt_text)

        score_delta = 0
        if record.audit_before is not None and record.audit_after is not None:
            score_delta = record.audit_after.score - record.audit_before.score
        slug_before = record.slug_before or original.slug
        slug_after = record.slug_after or slug_before
        return SeoOptimizationComparison(
            changes=changes,
            audit_before=record.audit_before,
            audit_after=record.audit_after,
            score_delta=score_delta,
            slug_before=slug_before,
            slug_after=slug_after,
            slug_preserved=record.slug_preserved,
            url_changed=record.url_changed,
            original_preserved=record.original_preserved,
            ranking_improvement_claimed=False,
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    async def get_record_view(self, record_id: str) -> SeoOptimizationRecordView:
        record = await self._require_record(record_id)
        if record.status == "queued":
            self._ensure_worker()
            self._notify_worker()
        return SeoOptimizationRecordView(
            record=record,
            comparison=self._comparison(record),
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    # ------------------------------------------------------------------- save

    async def save_record(
        self,
        record_id: str,
        *,
        target: str = "new_draft",
        confirm: bool = False,
        idempotency_key: str = "",
    ) -> SeoSaveResult:
        # ``idempotency_key`` is accepted for API symmetry; saves are idempotent
        # per record (draft creation uses a deterministic CMS key and terminal
        # record states prevent duplicate updates).
        _ = idempotency_key
        if target not in ("new_draft", "update_existing"):
            raise ContentValidationError(
                "target must be 'new_draft' or 'update_existing'."
            )
        record = await self._require_record(record_id)
        if record.optimized is None:
            if record.status in ("queued", "running"):
                raise ContentValidationError(
                    "This optimization is still in progress. Wait for it to "
                    "complete before saving."
                )
            raise ContentValidationError(
                "Only completed optimizations can be saved. Retry failed "
                "optimizations before saving."
            )
        if target == "update_existing" and not confirm:
            raise ContentValidationError(
                "Updating the existing blog requires explicit confirmation "
                "(confirm=true). Nothing was changed."
            )
        async with self._lock(record.blog_id):
            record = await self._require_record(record_id)
            if record.status == "updated":
                if target == "update_existing":
                    current = await self._safe_get_blog(
                        record.saved_blog_id or record.blog_id
                    )
                    return SeoSaveResult(
                        record=record,
                        blog=current,
                        comparison=self._comparison(record),
                        already_saved=True,
                        message=(
                            "This optimization was already applied to the "
                            "existing blog."
                        ),
                        disclaimer=OPTIMIZER_DISCLAIMER,
                    )
                raise ContentValidationError(
                    "This optimization was already applied to the existing "
                    "blog. Run a new optimization to create another draft."
                )
            if record.status == "saved_draft" and target == "new_draft":
                existing = await self._safe_get_blog(record.saved_blog_id)
                if existing is not None:
                    return SeoSaveResult(
                        record=record,
                        blog=existing,
                        comparison=self._comparison(record),
                        already_saved=True,
                        message=(
                            "The optimized draft was already saved; the "
                            "existing draft is returned without creating a "
                            "duplicate."
                        ),
                        disclaimer=OPTIMIZER_DISCLAIMER,
                    )
            if record.status not in ("completed", "saved_draft"):
                if record.status in ("queued", "running"):
                    raise ContentValidationError(
                        "This optimization is still in progress. Wait for it "
                        "to complete before saving."
                    )
                raise ContentValidationError(
                    "Only completed optimizations can be saved."
                )
            if record.optimized is None:
                raise ContentValidationError(
                    "This optimization has no optimized content to save."
                )
            if target == "new_draft":
                return await self._save_new_draft(record)
            return await self._apply_to_existing(record)

    async def _save_new_draft(
        self, record: SeoOptimizationRecord
    ) -> SeoSaveResult:
        optimized = record.optimized
        if optimized is None:
            raise ContentValidationError(
                "This optimization has no optimized content to save."
            )
        original = record.original
        if original is None:
            original = await self.blog_service.get_blog(record.blog_id)
            record.original = original.model_copy(deep=True)
        fields = self._optimized_fields(original, optimized)
        if not fields:
            raise ContentValidationError(
                "There are no optimized changes to save as a new draft."
            )
        payload = {
            field: getattr(original, field)
            for field in BlogInput.model_fields
            if hasattr(original, field)
        }
        payload.update(fields)
        base_slug = (original.slug or original.title or "blog")[:60].strip("-")
        draft_slug = slugify(f"{base_slug}-optimized") or "optimized-draft"
        payload["slug"] = draft_slug
        prepared = BlogInput.model_validate(payload)
        report = self.blog_service.validation.validate(prepared, strict=False)
        if not report.valid:
            raise ContentValidationError(
                "Draft was not saved: " + " ".join(report.errors)
            )
        created = await self.blog_service.save_draft(
            prepared,
            idempotency_key=f"seo-optimizer:{record.id}:draft",
        )
        now = utcnow()
        record.status = "saved_draft"
        record.saved_mode = "new_draft"
        record.saved_blog_id = created.id
        record.saved_blog_url = created.url
        record.saved_at = now
        record.updated_at = now
        record.original_preserved = True
        record.slug_before = record.slug_before or original.slug
        record.slug_after = record.slug_before
        record.url_before = record.url_before or original.url
        record.url_after = record.url_before
        record.slug_preserved = True
        record.url_changed = False
        record.error = ""
        record.error_code = ""
        await self.store.save_record(record)
        message = (
            "Saved the optimized content as a new CMS draft "
            f"('{created.title}', status: {created.status}, slug: "
            f"{created.slug}). The original post was not modified and "
            "nothing was published."
        )
        return SeoSaveResult(
            record=record,
            blog=created,
            comparison=self._comparison(record),
            already_saved=False,
            message=message,
            disclaimer=OPTIMIZER_DISCLAIMER,
        )

    async def _apply_to_existing(
        self, record: SeoOptimizationRecord
    ) -> SeoSaveResult:
        optimized = record.optimized
        if optimized is None:
            raise ContentValidationError(
                "This optimization has no optimized content to save."
            )
        current = await self.blog_service.get_blog(record.blog_id)
        snapshot = record.original
        orig_updated = _norm_dt(snapshot.updated_at if snapshot else None)
        cur_updated = _norm_dt(current.updated_at)
        if (
            orig_updated is not None
            and cur_updated is not None
            and orig_updated != cur_updated
        ):
            raise ContentValidationError(
                "The blog changed after this optimization was generated. "
                "Run the optimizer again before applying changes."
            )
        reference = snapshot or current
        intended = self._optimized_fields(reference, optimized)
        fields = self._optimized_fields(current, optimized)
        if not fields:
            if not intended:
                raise ContentValidationError(
                    "There are no optimized changes to apply to the existing "
                    "blog."
                )
            # The CMS already matches the optimized fields (e.g. a previous
            # save persisted the update but the record failed to save).
            updated = current
            already_applied = True
        else:
            merged = {
                field: getattr(current, field)
                for field in BlogInput.model_fields
                if hasattr(current, field)
            }
            merged.update(fields)
            merged["slug"] = current.slug
            prepared = BlogInput.model_validate(merged)
            report = self.blog_service.validation.validate(
                prepared, strict=False
            )
            if not report.valid:
                raise ContentValidationError(
                    "Update blocked by validation: " + " ".join(report.errors)
                )
            patch = BlogPatch(**fields)
            updated = await self.blog_service.update_blog(
                record.blog_id, patch
            )
            already_applied = False

        now = utcnow()
        slug_before = record.slug_before or current.slug
        url_before = record.url_before or current.url
        record.status = "updated"
        record.saved_mode = "update_existing"
        record.saved_blog_id = updated.id
        record.saved_blog_url = updated.url
        record.saved_at = now
        record.updated_at = now
        record.original_preserved = True
        record.slug_before = slug_before
        record.slug_after = updated.slug
        record.url_before = url_before
        record.url_after = updated.url
        record.slug_preserved = bool(updated.slug == slug_before)
        record.url_changed = bool(updated.url != url_before)
        record.error = ""
        record.error_code = ""
        await self.store.save_record(record)

        if already_applied:
            message = (
                "The existing blog already matches the optimized content; "
                "marked this optimization as applied without another update."
            )
        elif record.slug_preserved and not record.url_changed:
            message = (
                "Updated the existing blog with the confirmed optimization. "
                f"Status remained '{updated.status}' (nothing was published) "
                f"and the existing slug/URL ('{updated.slug}', "
                f"'{updated.url}') were preserved."
            )
        else:
            message = (
                "Updated the existing blog with the confirmed optimization. "
                "Warning: the CMS reported slug "
                f"'{updated.slug}' / URL '{updated.url}' (previously "
                f"'{current.slug}' / '{current.url}'). Review the live URL."
            )
        return SeoSaveResult(
            record=record,
            blog=updated,
            comparison=self._comparison(record),
            already_saved=already_applied,
            message=message,
            disclaimer=OPTIMIZER_DISCLAIMER,
        )
