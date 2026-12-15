"""SEO schemas: keyword research, metadata and audit."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

SearchIntent = Literal["informational", "commercial", "transactional", "navigational"]


class KeywordResearch(BaseModel):
    topic: str
    primary_keyword: str
    secondary_keywords: list[str] = Field(default_factory=list)
    search_intent: SearchIntent = "informational"
    related_questions: list[str] = Field(default_factory=list)
    content_angle: str = ""

    @field_validator("search_intent", mode="before")
    @classmethod
    def _normalize_intent(cls, value: object) -> object:
        if not isinstance(value, str):
            return "informational"
        text = value.strip().lower()
        for intent in ("informational", "commercial", "transactional", "navigational"):
            if intent in text:
                return intent
        return "informational"


class SeoMetadata(BaseModel):
    meta_title: str
    meta_description: str
    slug: str
    excerpt: str
    focus_keyword: str
    secondary_keywords: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    og_title: str = ""
    og_description: str = ""
    schema_type: str = "BlogPosting"


class SeoAudit(BaseModel):
    score: int = Field(ge=0, le=100)
    issues: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    checks: dict[str, bool] = Field(default_factory=dict)


class SeoOptimization(BaseModel):
    metadata: SeoMetadata
    audit: SeoAudit
    focus_keyword: str
