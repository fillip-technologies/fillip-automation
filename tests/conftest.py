"""Shared fixtures: a deterministic fake Claude so tests never call the API."""

from __future__ import annotations

from typing import Any

import pytest

from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.schemas.analytics import PerformanceInsight
from fillip_content.schemas.blog import ArticleDraft, BlogOutline, FAQItem, OutlineSection
from fillip_content.schemas.common import EditorialReview, ResearchInsights
from fillip_content.schemas.seo import KeywordResearch, SeoMetadata
from fillip_content.schemas.seo_optimizer import SeoOptimizationDraft
from fillip_content.schemas.social import SocialCopy

TOPIC = "AI automation for small business"
KEYWORD = "ai automation for small business"
TITLE = "AI Automation for Small Business: A Practical Guide"


def article_body() -> str:
    paragraph = (
        "Small businesses can apply AI automation to repetitive, well-defined tasks "
        "such as invoice processing, lead qualification, support triage and reporting. "
        "The practical approach is to map the process, measure the baseline, automate "
        "one narrow step, and keep a human reviewer in the loop until quality is proven. "
        "This reduces risk while creating measurable time savings and fewer handoff "
        "errors. Teams should also document exceptions, monitor outputs and review "
        "access controls before expanding automation to customer-facing workflows."
    )
    sections = [
        "Where automation creates value",
        "How to choose the first workflow",
        "Implementation steps that reduce risk",
        "Measuring results and scaling safely",
    ]
    parts = [
        f"# {TITLE}",
        "",
        f"{KEYWORD} is no longer only an enterprise topic. Practical, scoped automation "
        "helps lean teams remove repetitive work while keeping service quality high.",
    ]
    for heading in sections:
        parts.extend(["", f"## {heading}", "", paragraph, "", paragraph])
    parts.extend(
        [
            "",
            "## FAQ",
            "",
            "### Is AI automation expensive for a small business?",
            "Start with a narrow workflow and a measured pilot; costs scale with scope.",
            "",
            "### Do we need to replace existing tools?",
            "Usually not. Most first automations connect the tools a team already uses.",
            "",
        ]
    )
    return "\n".join(parts)


def default_responses() -> dict[type, Any]:
    return {
        ResearchInsights: {
            "summary": (
                "AI automation for small business focuses on narrow, repetitive tasks "
                "where measurable time savings are realistic and human review remains "
                "available for exceptions."
            ),
            "key_points": [
                "Start with one well-defined process.",
                "Measure the baseline before automating.",
                "Keep humans in the loop for exceptions.",
                "Document access controls and monitoring.",
            ],
            "search_intent": "informational",
            "related_questions": [
                "What processes should a small business automate first?",
                "How much does AI automation cost?",
                "How do you measure automation ROI?",
            ],
        },
        KeywordResearch: {
            "topic": TOPIC,
            "primary_keyword": KEYWORD,
            "secondary_keywords": [
                "small business automation",
                "ai workflow automation",
                "business process automation",
            ],
            "search_intent": "informational",
            "related_questions": ["Which tasks should be automated first?"],
            "content_angle": "A practical, low-risk starting guide for lean teams.",
        },
        BlogOutline: {
            "title": TITLE,
            "search_intent": "informational",
            "primary_keyword": KEYWORD,
            "secondary_keywords": ["business process automation"],
            "target_word_count": 800,
            "sections": [
                OutlineSection(
                    heading="Where automation creates value", key_points=["Invoices", "Support"]
                ),
                OutlineSection(
                    heading="How to choose the first workflow", key_points=["Volume", "Risk"]
                ),
                OutlineSection(
                    heading="Implementation steps that reduce risk",
                    key_points=["Map", "Pilot"],
                ),
                OutlineSection(
                    heading="Measuring results and scaling safely",
                    key_points=["Baseline", "Monitoring"],
                ),
            ],
            "faq": [
                FAQItem(
                    question="Is AI automation expensive for a small business?",
                    answer="Start with a narrow pilot and scale with proven results.",
                )
            ],
        },
        ArticleDraft: {
            "title": TITLE,
            "excerpt": (
                "A practical guide to AI automation for small business, from choosing a "
                "first workflow to measuring results and scaling safely."
            ),
            "body_markdown": article_body(),
            "tags": ["AI automation", "business process automation", "SMB"],
            "category": "AI Automation",
        },
        SeoMetadata: {
            "meta_title": TITLE,
            "meta_description": (
                "AI automation for small business helps teams cut repetitive work, "
                "improve accuracy and scale operations with low-risk, practical workflows."
            ),
            "slug": "ai-automation-for-small-business",
            "excerpt": (
                "A practical guide to AI automation for small business, from choosing a "
                "first workflow to measuring results and scaling safely."
            ),
            "focus_keyword": KEYWORD,
            "secondary_keywords": ["business process automation", "ai workflow automation"],
            "tags": ["AI automation", "business process automation", "SMB"],
            "og_title": TITLE,
            "og_description": "A practical guide for lean teams starting with AI automation.",
            "schema_type": "BlogPosting",
        },
        EditorialReview: {
            "issues": ["Add one concrete example to the implementation section."],
            "suggestions": ["Consider a short checklist before the FAQ."],
        },
        SeoOptimizationDraft: {
            "title": TITLE,
            "meta_title": TITLE,
            "meta_description": (
                "AI automation for small business helps teams cut repetitive work "
                "and scale operations with low-risk workflows."
            ),
            "excerpt": (
                "A practical guide to AI automation for small business, from choosing "
                "a first workflow to measuring results."
            ),
            "slug_suggestion": "",
            "focus_keyword": KEYWORD,
            "secondary_keywords": ["business process automation", "ai workflow automation"],
            "tags": ["AI automation", "business process automation", "SMB"],
            "headings": [
                "Where automation creates value",
                "How to choose the first workflow",
                "Implementation steps that reduce risk",
                "Measuring results and scaling safely",
            ],
            "body_markdown": article_body(),
            "content_gaps": ["Add one concrete rollout checklist."],
            "internal_link_suggestions": [],
            "faq": [
                FAQItem(
                    question="Is AI automation expensive for a small business?",
                    answer="Start with a narrow pilot and scale with proven results.",
                )
            ],
            "image_alt_text": "Team reviewing an AI automation workflow dashboard.",
            "outdated_sections": [],
            "change_summary": [
                "Refreshed the title and meta description.",
                "Improved headings and expanded the implementation section.",
            ],
        },
        SocialCopy: {
            "caption": (
                "Practical AI automation for small businesses: start with one narrow "
                "workflow, measure the baseline, and keep humans in the loop for "
                "exceptions."
            ),
            "title": "",
            "description": "",
            "hashtags": ["AI automation", "small business", "Fillip Technologies"],
        },
        PerformanceInsight: {
            "summary": "The post reached 1,200 impressions with steady engagement.",
            "strengths": ["Strong reach for a first post"],
            "suggestions": ["Reply to comments within a day"],
        },
    }


class FakeClaude:
    """Duck-typed ClaudeClient used by service/workflow tests."""

    def __init__(self, responses: dict[type, Any] | None = None) -> None:
        self.responses = responses or default_responses()
        self.calls: list[dict[str, Any]] = []

    async def generate_json(self, *, prompt, system, schema, max_tokens=None):
        self.calls.append({"prompt": prompt, "system": system, "schema": schema})
        value = self.responses.get(schema)
        if value is None:
            raise AssertionError(f"FakeClaude has no response for {schema.__name__}")
        if callable(value):
            value = value(prompt)
        if isinstance(value, schema):
            return value
        return schema.model_validate(value)

    async def aclose(self) -> None:
        return None


@pytest.fixture
def test_settings(tmp_path) -> Settings:
    return Settings(
        anthropic_api_key="test-key",
        anthropic_model="claude-test",
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        mock_cms_base_url="https://mock.fillip.local",
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-social-token-key",
        log_level="WARNING",
        _env_file=None,
    )


@pytest.fixture
def fake_claude() -> FakeClaude:
    return FakeClaude()


@pytest.fixture
def runtime(test_settings, fake_claude) -> Runtime:
    return Runtime(test_settings, claude_factory=lambda: fake_claude)
