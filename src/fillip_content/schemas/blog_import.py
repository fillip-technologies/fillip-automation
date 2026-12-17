"""Blog file import result schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ImportFileStatus = Literal["imported", "skipped", "failed"]


class BlogFileImportResult(BaseModel):
    filename: str
    blog_id: str = ""
    slug: str = ""
    status: ImportFileStatus
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ImportBlogFilesResult(BaseModel):
    results: list[BlogFileImportResult] = Field(default_factory=list)
    imported: int = 0
    skipped: int = 0
    failed: int = 0
