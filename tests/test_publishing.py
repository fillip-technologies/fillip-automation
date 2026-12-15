"""Drafting, publishing, duplicate prevention and the full mock workflow."""

from __future__ import annotations

import asyncio

import pytest
from conftest import TOPIC

from fillip_content.container import Runtime
from fillip_content.errors import CMSRequestError, ContentValidationError
from fillip_content.mcp.server import create_server
from fillip_content.schemas.blog import BlogInput, BlogPatch


def test_save_draft_and_update(runtime: Runtime) -> None:
    async def scenario() -> None:
        blog = await runtime.blog_service.save_draft(
            BlogInput(title="Draft title", body_markdown="# Draft\n\nSome body.")
        )
        assert blog.status == "draft"
        assert blog.slug == "draft-title"

        updated = await runtime.blog_service.update_blog(
            blog.id, BlogPatch(title="Updated draft title")
        )
        assert updated.title == "Updated draft title"

        fetched = await runtime.blog_service.get_blog(blog.id)
        assert fetched.title == "Updated draft title"
        assert fetched.status == "draft"

    asyncio.run(scenario())


def test_generated_blog_is_not_published_without_explicit_request(
    runtime: Runtime,
) -> None:
    async def scenario() -> None:
        result = await runtime.blog_service.generate_blog(
            topic=TOPIC, publish=False, generate_image=False, target_word_count=800
        )
        assert result.mode == "draft"
        assert result.blog.status == "draft"
        assert result.publish_result is None
        assert result.validation.valid is True
        assert result.research_source_type == "model_generated_background_knowledge"
        assert result.research_note
        assert result.blog.featured_image == ""

    asyncio.run(scenario())


def test_workflow_omits_image_when_no_provider_and_warns(runtime: Runtime) -> None:
    async def scenario() -> None:
        result = await runtime.blog_service.generate_blog(
            topic=TOPIC, publish=False, generate_image=True, target_word_count=800
        )
        assert any("Featured image omitted" in warning for warning in result.warnings)

    asyncio.run(scenario())


def test_complete_mock_workflow_publishes_and_prevents_duplicates(
    runtime: Runtime,
) -> None:
    async def scenario() -> None:
        result = await runtime.blog_service.generate_blog(
            topic=TOPIC,
            category="AI Automation",
            publish=True,
            generate_image=False,
            target_word_count=800,
        )
        assert result.mode == "published"
        assert result.publish_result is not None
        assert result.publish_result.status == "published"
        assert result.publish_result.simulated is True
        assert result.publish_result.url.startswith("https://mock.fillip.local/blog/")
        assert result.blog.status == "published"
        assert result.steps == [
            "research",
            "seo_keywords",
            "outline",
            "article",
            "seo_metadata",
            "validation",
            "save_draft",
            "publish",
        ]

        duplicate = await runtime.blog_service.publish_blog(result.blog.id)
        assert duplicate.status == "published"
        assert duplicate.url == result.publish_result.url
        assert "duplicate" in duplicate.message.lower()

    asyncio.run(scenario())


def test_publish_is_blocked_for_incomplete_draft(runtime: Runtime) -> None:
    async def scenario() -> None:
        blog = await runtime.blog_service.save_draft(
            BlogInput(
                title="Incomplete draft", body_markdown="# Draft\n\nToo short to publish."
            )
        )
        with pytest.raises(ContentValidationError, match="Publishing blocked"):
            await runtime.blog_service.publish_blog(blog.id)

        fetched = await runtime.blog_service.get_blog(blog.id)
        assert fetched.status == "draft"

    asyncio.run(scenario())


def test_publish_failure_does_not_report_success(runtime: Runtime) -> None:
    async def scenario() -> None:
        result = await runtime.blog_service.generate_blog(
            topic=TOPIC, publish=False, generate_image=False, target_word_count=800
        )

        async def failing_publish(blog_id: str):
            raise CMSRequestError("Simulated CMS publish failure.")

        runtime.cms.publish_blog = failing_publish  # type: ignore[method-assign]
        with pytest.raises(CMSRequestError, match="Simulated CMS publish failure"):
            await runtime.blog_service.publish_blog(result.blog.id)

    asyncio.run(scenario())


def test_full_workflow_through_mcp_tool(runtime: Runtime) -> None:
    async def scenario() -> None:
        server = create_server(runtime=runtime)
        result = await server.call_tool(
            "generate_blog",
            {
                "topic": TOPIC,
                "publish": True,
                "generate_image": False,
                "target_word_count": 800,
            },
        )
        assert result.is_error is False
        assert result.structured_content["mode"] == "published"
        assert result.structured_content["publish_result"]["simulated"] is True

    asyncio.run(scenario())


def test_optimize_blog_seo_tool(runtime: Runtime) -> None:
    async def scenario() -> None:
        server = create_server(runtime=runtime)
        result = await server.call_tool(
            "optimize_blog_seo",
            {
                "title": "AI automation for small business",
                "body_markdown": "# AI automation for small business\n\n" + "word " * 700,
                "focus_keyword": "ai automation for small business",
            },
        )
        assert result.is_error is False
        metadata = result.structured_content["metadata"]
        assert metadata["slug"] == "ai-automation-for-small-business"
        assert metadata["focus_keyword"] == "ai automation for small business"
        assert 0 <= result.structured_content["audit"]["score"] <= 100

    asyncio.run(scenario())


def test_ai_editorial_review_merges_warnings(runtime: Runtime) -> None:
    async def scenario() -> None:
        server = create_server(runtime=runtime)
        result = await server.call_tool(
            "validate_blog_content",
            {
                "blog": {
                    "title": "AI automation for small business",
                    "body_markdown": "# AI automation for small business\n\nShort body.",
                },
                "strict": False,
                "ai_review": True,
            },
        )
        assert result.is_error is False
        warnings = result.structured_content["warnings"]
        assert any("Editorial issue" in warning for warning in warnings)

    asyncio.run(scenario())
