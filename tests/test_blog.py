"""Blog schemas, sanitisation and deterministic validation."""

from __future__ import annotations

from conftest import KEYWORD, TITLE, article_body

from fillip_content.schemas.blog import BlogInput, slugify
from fillip_content.services.validation_service import ValidationService
from fillip_content.utils.text import sanitize_markdown, word_count


def _valid_blog() -> BlogInput:
    return BlogInput(
        title=TITLE,
        body_markdown=article_body(),
        excerpt="A practical guide to AI automation for small business.",
        category="AI Automation",
        tags=["AI automation"],
        meta_title=TITLE,
        meta_description=(
            "AI automation for small business helps teams cut repetitive work, improve "
            "accuracy and scale operations with practical, low-risk workflows."
        ),
        focus_keyword=KEYWORD,
        slug="ai-automation-for-small-business",
        featured_image="https://mock.fillip.local/media/image.png",
        alt_text="AI automation for small business illustration",
    )


def test_slugify_and_derived_slug() -> None:
    assert slugify("AI Automation: A Practical Guide!") == "ai-automation-a-practical-guide"
    blog = BlogInput(title="My First Blog Post", body_markdown="Body")
    assert blog.slug == "my-first-blog-post"
    explicit = BlogInput(title="T", body_markdown="B", slug="Custom Slug")
    assert explicit.slug == "custom-slug"


def test_sanitizer_removes_dangerous_markup() -> None:
    dirty = (
        '<p onclick="alert(1)">Hello</p>'
        "<script>alert('x')</script>"
        "<style>body{}</style>"
        "<iframe src=\"https://evil.test\"></iframe>"
        '<a href="javascript:alert(1)">link</a>'
    )
    clean = sanitize_markdown(dirty)
    assert "Hello" in clean
    assert "script" not in clean.lower()
    assert "onclick" not in clean.lower()
    assert "javascript:" not in clean.lower()
    assert "iframe" not in clean.lower()


def test_word_count_ignores_markdown() -> None:
    assert word_count("# Title\n\n**Hello** [world](https://example.com)") == 3


def test_validation_requires_core_fields() -> None:
    report = ValidationService(_settings()).validate(
        BlogInput(title="", body_markdown="", slug=""), strict=False
    )
    assert report.valid is False
    assert any("title" in error.lower() for error in report.errors)
    assert any("body" in error.lower() for error in report.errors)


def test_validation_strict_requires_seo_fields() -> None:
    blog = BlogInput(title="A short draft", body_markdown="Only a few words here.")
    report = ValidationService(_settings()).validate(blog, strict=True)
    assert report.valid is False
    assert any("focus_keyword" in error for error in report.errors)
    assert any("meta_title" in error for error in report.errors)
    assert any("300" in error for error in report.errors)


def test_valid_publish_ready_content() -> None:
    report = ValidationService(_settings()).validate(_valid_blog(), strict=True)
    assert report.valid is True
    assert report.word_count >= 600
    assert report.reading_time_minutes >= 3
    assert report.checks["keyword_in_title"] is True
    assert report.checks["keyword_in_body"] is True


def test_validation_blocks_unsafe_html() -> None:
    blog = _valid_blog()
    blog.body_markdown += "\n<script>alert(1)</script>"
    report = ValidationService(_settings()).validate(blog, strict=True)
    assert report.valid is False
    assert any("unsafe HTML" in error for error in report.errors)


def test_short_article_is_warning_for_draft_error_for_publish() -> None:
    blog = BlogInput(title="A short draft", body_markdown="A few words only.")
    draft = ValidationService(_settings()).validate(blog, strict=False)
    assert draft.valid is True
    assert any("600" in warning or "300" in warning for warning in draft.warnings)


def _settings():
    from fillip_content.config.settings import Settings

    return Settings(_env_file=None)
