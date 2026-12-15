"""Shared schemas: company profile, research, media and validation results."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class CompanyProfile(BaseModel):
    """Configurable company context used to keep generated content on-brand."""

    name: str
    description: str
    categories: list[str] = Field(default_factory=list)
    website: str | None = None
    author_name: str = ""
    default_language: str = "en"


class SourceRef(BaseModel):
    """A research source. URLs are only ever populated from a configured provider."""

    title: str
    url: str
    published_at: str | None = None
    snippet: str | None = None

    @field_validator("url")
    @classmethod
    def _http_only(cls, value: str) -> str:
        value = value.strip()
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("source URL must start with http:// or https://")
        return value


class ResearchInsights(BaseModel):
    """Structured Claude output for topic research."""

    summary: str
    key_points: list[str] = Field(default_factory=list)
    search_intent: str = ""
    related_questions: list[str] = Field(default_factory=list)


class TopicResearch(BaseModel):
    """Topic research result, explicitly labelled with how it was produced."""

    topic: str
    summary: str
    key_points: list[str] = Field(default_factory=list)
    search_intent: str = ""
    related_questions: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    source_type: Literal[
        "web_research", "model_generated_background_knowledge"
    ] = "model_generated_background_knowledge"
    research_configured: bool = False
    provider: str | None = None
    note: str = ""


class MediaAsset(BaseModel):
    """Generated/uploaded media, with mock results clearly marked simulated."""

    url: str
    mime_type: str
    file_size_bytes: int | None = None
    alt_text: str = ""
    prompt: str = ""
    simulated: bool = False
    provider: str | None = None


class EditorialReview(BaseModel):
    """Optional Claude editorial review of a blog draft."""

    issues: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)


class ValidationReport(BaseModel):
    """Deterministic content validation result used before publishing."""

    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    checks: dict[str, bool] = Field(default_factory=dict)
    word_count: int = 0
    reading_time_minutes: float = 0.0
