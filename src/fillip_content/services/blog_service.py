"""Blog orchestration: drafts, updates, publishing and the full workflow."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fillip_content.ai.base import AIProvider
from fillip_content.ai.prompts import article as article_prompt
from fillip_content.ai.prompts import outline as outline_prompt
from fillip_content.config.settings import Settings
from fillip_content.errors import ContentValidationError, FillipError
from fillip_content.integrations.cms.base import CMSClient
from fillip_content.schemas.blog import (
    ArticleDraft,
    Blog,
    BlogInput,
    BlogList,
    BlogOutline,
    BlogPatch,
    BlogStatus,
    DeleteResult,
    GeneratedBlog,
    PublishResult,
    slugify,
)
from fillip_content.schemas.common import MediaAsset
from fillip_content.schemas.seo import KeywordResearch
from fillip_content.services.media_service import MediaService
from fillip_content.services.research_service import ResearchService
from fillip_content.services.seo_service import SeoService
from fillip_content.services.validation_service import ValidationService
from fillip_content.utils.logging import get_logger
from fillip_content.utils.text import sanitize_markdown

log = get_logger("blog")


class BlogService:
    def __init__(
        self,
        settings: Settings,
        cms: CMSClient,
        research: ResearchService,
        seo: SeoService,
        validation: ValidationService,
        media: MediaService,
        claude_factory: Callable[[], AIProvider],
    ) -> None:
        self.settings = settings
        self.cms = cms
        self.research = research
        self.seo = seo
        self.validation = validation
        self.media = media
        self._claude_factory = claude_factory

    # ------------------------------------------------------------------ drafts

    def _prepare(self, blog: BlogInput) -> Blog:
        data = blog.model_dump()
        data["body_markdown"] = sanitize_markdown(data.get("body_markdown", ""))
        data["excerpt"] = sanitize_markdown(data.get("excerpt", ""))
        data["author_name"] = (data.get("author_name") or "").strip() or (
            self.settings.company_author_name
        )
        data["schema_type"] = data.get("schema_type") or "BlogPosting"
        data["og_title"] = data.get("og_title") or data.get("meta_title") or data["title"]
        data["og_description"] = (
            data.get("og_description") or data.get("meta_description") or data["excerpt"]
        )
        data["og_image"] = data.get("og_image") or data.get("featured_image") or ""
        return Blog.model_validate(data)

    async def save_draft(
        self, blog: BlogInput, *, idempotency_key: str | None = None
    ) -> Blog:
        prepared = self._prepare(blog)
        report = self.validation.validate(prepared, strict=False)
        if not report.valid:
            raise ContentValidationError(
                "Draft was not saved: " + " ".join(report.errors)
            )
        created = await self.cms.create_blog(
            prepared, idempotency_key or f"draft-{uuid.uuid4().hex}"
        )
        log.info("Draft saved in %s CMS: %s", self.cms.mode, created.id)
        return created

    async def create_blog(
        self, blog: BlogInput, *, idempotency_key: str | None = None
    ) -> Blog:
        """Create a draft. This is an explicit alias of `save_draft`; never publishes."""
        return await self.save_draft(blog, idempotency_key=idempotency_key)

    async def delete_blog(self, blog_id: str, *, confirm: bool = False) -> DeleteResult:
        if not confirm:
            raise ContentValidationError(
                "Deleting a blog is permanent and cannot be undone. Ask the user to "
                "confirm, then call delete_blog again with confirm=True."
            )
        slug = await self.cms.delete_blog(blog_id)
        log.info("Blog deleted in %s CMS: %s", self.cms.mode, slug)
        simulated = self.cms.mode == "mock"
        return DeleteResult(
            slug=slug,
            deleted=True,
            simulated=simulated,
            cms_mode=self.cms.mode,
            message=(
                "Blog post deleted permanently from the mock CMS."
                if simulated
                else "Blog post deleted permanently from the Fillip CMS."
            ),
        )

    async def update_blog(self, blog_id: str, patch: BlogPatch) -> Blog:
        fields = patch.fields()
        if not fields:
            raise ContentValidationError("No update fields were provided.")
        if "body_markdown" in fields:
            fields["body_markdown"] = sanitize_markdown(fields["body_markdown"] or "")
        if "excerpt" in fields:
            fields["excerpt"] = sanitize_markdown(fields["excerpt"] or "")
        if "title" in fields and not (fields["title"] or "").strip():
            raise ContentValidationError("A blog title cannot be empty.")
        updated = await self.cms.update_blog(blog_id, fields)
        log.info("Blog updated in %s CMS: %s", self.cms.mode, blog_id)
        return updated

    async def get_blog(self, blog_id: str) -> Blog:
        return await self.cms.get_blog(blog_id)

    async def list_blogs(
        self,
        *,
        status: BlogStatus | None = None,
        category: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> BlogList:
        return await self.cms.list_blogs(
            status=status, category=category, limit=limit, offset=offset
        )

    # --------------------------------------------------------------- publishing

    async def publish_blog(
        self, blog_id: str, *, published: bool = True
    ) -> PublishResult:
        if not published:
            result = await self.cms.publish_blog(blog_id, published=False)
            log.info("Unpublish result for %s in %s CMS: %s", blog_id, self.cms.mode, result.status)
            return result

        blog = await self.cms.get_blog(blog_id)

        if blog.status == "published":
            return PublishResult(
                blog_id=blog.id,
                status="published",
                url=blog.url,
                simulated=blog.simulated,
                cms_mode=self.cms.mode,
                published_at=blog.published_at,
                message="Already published; duplicate publication prevented.",
            )

        prepared = self._prepare(BlogInput.model_validate(blog.model_dump()))
        report = self.validation.validate(prepared, strict=True)
        if not report.valid:
            raise ContentValidationError(
                "Publishing blocked by validation: " + " ".join(report.errors)
            )

        if (
            prepared.body_markdown != blog.body_markdown
            or prepared.excerpt != blog.excerpt
        ):
            blog = await self.cms.update_blog(
                blog.id,
                {
                    "body_markdown": prepared.body_markdown,
                    "content_format": prepared.content_format,
                    "excerpt": prepared.excerpt,
                },
            )

        result = await self.cms.publish_blog(blog.id)
        log.info(
            "Publish result for %s in %s CMS: %s",
            blog.id,
            self.cms.mode,
            result.status,
        )
        return result

    # ---------------------------------------------------------------- generation

    async def generate_outline(
        self,
        *,
        topic: str,
        keywords: KeywordResearch,
        category: str = "",
        target_word_count: int = 1200,
        research_summary: str = "",
        key_points: list[str] | None = None,
        language: str | None = None,
        description: str = "",
        audience: str = "",
        tone: str = "",
    ) -> BlogOutline:
        prompt = outline_prompt.build_prompt(
            topic=topic,
            company_name=self.settings.company_name,
            categories=self.settings.category_list,
            research_summary=research_summary,
            key_points=key_points or [],
            primary_keyword=keywords.primary_keyword,
            secondary_keywords=keywords.secondary_keywords,
            category=category,
            target_word_count=target_word_count,
            language=language or self.settings.default_language,
            description=description,
            audience=audience,
            tone=tone,
        )
        claude = self._claude_factory()
        outline = await claude.generate_json(
            prompt=prompt,
            system=outline_prompt.SYSTEM,
            schema=BlogOutline,
            max_tokens=min(self.settings.anthropic_max_tokens, 2500),
        )
        outline.primary_keyword = outline.primary_keyword or keywords.primary_keyword
        outline.secondary_keywords = (
            outline.secondary_keywords or keywords.secondary_keywords
        )
        if not outline.sections:
            raise ContentValidationError(
                "Claude returned an outline without sections. Retry the request."
            )
        return outline

    async def generate_article(
        self,
        *,
        topic: str,
        outline: BlogOutline,
        keywords: KeywordResearch,
        category: str = "",
        target_word_count: int = 1200,
        language: str | None = None,
        description: str = "",
        audience: str = "",
        tone: str = "",
    ) -> ArticleDraft:
        prompt = article_prompt.build_prompt(
            company_name=self.settings.company_name,
            company_description=self.settings.company_description,
            outline_json=outline.model_dump_json(),
            primary_keyword=keywords.primary_keyword,
            secondary_keywords=keywords.secondary_keywords,
            category=category or outline.title,
            target_word_count=target_word_count,
            language=language or self.settings.default_language,
            description=description,
            audience=audience,
            tone=tone,
        )
        claude = self._claude_factory()
        article = await claude.generate_json(
            prompt=prompt,
            system=article_prompt.SYSTEM,
            schema=ArticleDraft,
            max_tokens=self.settings.anthropic_max_tokens,
        )
        if not article.body_markdown.strip():
            raise ContentValidationError(
                "Claude returned empty article content. Retry the request."
            )
        article.title = article.title.strip() or outline.title or topic
        article.category = article.category.strip() or category
        return article

    async def generate_blog(
        self,
        *,
        topic: str,
        description: str = "",
        audience: str = "",
        tone: str = "",
        category: str = "",
        publish: bool = False,
        generate_image: bool = True,
        target_word_count: int = 1200,
        language: str | None = None,
        idempotency_key: str | None = None,
    ) -> GeneratedBlog:
        topic = (topic or "").strip()
        if not topic:
            raise ContentValidationError("A blog topic is required.")
        target_word_count = max(300, min(int(target_word_count), 5000))
        language = language or self.settings.default_language
        description = (description or "").strip()
        audience = (audience or "").strip()
        tone = (tone or "").strip()
        category = category.strip() or (
            self.settings.category_list[0] if self.settings.category_list else ""
        )
        steps: list[str] = []
        warnings: list[str] = []

        research = await self.research.research_topic(
            topic, language=language
        )
        steps.append("research")

        keywords = await self.seo.research_keywords(
            topic, research=research, language=language
        )
        steps.append("seo_keywords")

        outline = await self.generate_outline(
            topic=topic,
            keywords=keywords,
            category=category,
            target_word_count=target_word_count,
            research_summary=research.summary,
            key_points=research.key_points,
            language=language,
            description=description,
            audience=audience,
            tone=tone,
        )
        steps.append("outline")

        article = await self.generate_article(
            topic=topic,
            outline=outline,
            keywords=keywords,
            category=category,
            target_word_count=target_word_count,
            language=language,
            description=description,
            audience=audience,
            tone=tone,
        )
        steps.append("article")

        metadata = await self.seo.generate_metadata(
            title=article.title,
            body_markdown=article.body_markdown,
            keywords=keywords,
            category=category or article.category,
            excerpt=article.excerpt,
            language=language,
        )
        steps.append("seo_metadata")

        image: MediaAsset | None = None
        if generate_image:
            if self.media.provider is None:
                warnings.append(
                    "Featured image omitted: no IMAGE_PROVIDER is configured."
                )
            else:
                try:
                    image = await self.media.generate_and_upload(
                        title=article.title,
                        category=category or article.category,
                        focus_keyword=keywords.primary_keyword,
                    )
                except FillipError as exc:
                    warnings.append(f"Featured image skipped: {exc}")
                if image is not None:
                    steps.append("featured_image")

        blog_input = BlogInput(
            title=article.title,
            slug=metadata.slug or slugify(article.title),
            excerpt=metadata.excerpt or article.excerpt,
            body_markdown=article.body_markdown,
            content_format="markdown",
            author_name=self.settings.company_author_name,
            category=category or article.category,
            tags=metadata.tags or article.tags,
            featured_image=image.url if image else "",
            alt_text=image.alt_text if image else "",
            meta_title=metadata.meta_title,
            meta_description=metadata.meta_description,
            focus_keyword=metadata.focus_keyword or keywords.primary_keyword,
            secondary_keywords=metadata.secondary_keywords
            or keywords.secondary_keywords,
            og_title=metadata.og_title,
            og_description=metadata.og_description,
            og_image=image.url if image else "",
            schema_type=metadata.schema_type or "BlogPosting",
            sources=research.sources,
        )

        report = self.validation.validate(blog_input, strict=True)
        steps.append("validation")

        if publish and not report.valid:
            blog = await self.save_draft(blog_input, idempotency_key=idempotency_key)
            warnings.append(
                "Publishing blocked by validation; the generated article was saved "
                "as a draft instead: " + " ".join(report.errors)
            )
            return GeneratedBlog(
                mode="failed",
                blog=blog,
                validation=report,
                steps=steps + ["save_draft"],
                warnings=warnings,
                research_source_type=research.source_type,
                research_note=research.note,
            )

        blog = await self.save_draft(blog_input, idempotency_key=idempotency_key)
        steps.append("save_draft")

        if not publish:
            return GeneratedBlog(
                mode="draft",
                blog=blog,
                validation=report,
                steps=steps,
                warnings=warnings + report.warnings,
                research_source_type=research.source_type,
                research_note=research.note,
            )

        result = await self.publish_blog(blog.id)
        steps.append("publish")
        if result.status == "published":
            blog = blog.model_copy(
                update={
                    "status": "published",
                    "published_at": result.published_at,
                    "url": result.url or blog.url,
                }
            )
            return GeneratedBlog(
                mode="published",
                blog=blog,
                validation=report,
                publish_result=result,
                steps=steps,
                warnings=warnings,
                research_source_type=research.source_type,
                research_note=research.note,
            )

        warnings.append(result.message or "The CMS reported a failed publication.")
        return GeneratedBlog(
            mode="failed",
            blog=blog,
            validation=report,
            publish_result=result,
            steps=steps,
            warnings=warnings,
            research_source_type=research.source_type,
            research_note=research.note,
        )

    # Used by the content tools to build a minimal keyword set.
    @staticmethod
    def keyword_hint(
        topic: str, primary_keyword: str = "", secondary_keywords: list[str] | None = None
    ) -> KeywordResearch:
        return KeywordResearch(
            topic=topic,
            primary_keyword=(primary_keyword or topic).strip(),
            secondary_keywords=secondary_keywords or [],
        )

