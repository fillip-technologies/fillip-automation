"""Blog import REST endpoints for the Fillip Dashboard."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Query, UploadFile
from pydantic import BaseModel, Field

from fillip_content.container import Runtime
from fillip_content.errors import FillipError
from fillip_content.schemas.blog_import import BlogFileImportResult, ImportBlogFilesResult
from fillip_content.services.blog_import_service import BlogImportService

from .deps import get_runtime

router = APIRouter(tags=["blogs"])


class ImportBlogFilesRequest(BaseModel):
    files: list[str] | None = None
    content_dir: str = ""


def _get_svc(runtime: Runtime) -> BlogImportService:
    return runtime.blog_import_service


@router.get("/files", summary="List available blog files in content directory")
async def list_blog_files(
    runtime: Runtime = Depends(get_runtime),
    content_dir: str = Query(default="", description="Content directory path"),
) -> dict:
    """List .md/.txt files available for server-side import."""
    svc = _get_svc(runtime)
    root = svc._root(content_dir)
    if not root.exists() or not root.is_dir():
        return {
            "items": [],
            "details": [],
            "total": 0,
            "path": str(root),
            "exists": False,
        }
    files = svc._all_files(root)
    imports = await svc.store.list_imports()
    details = []
    for path in files:
        name = svc._display_name(root, path)
        key = svc._registry_key(root, path)
        record = imports.get(key)
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        details.append(
            {
                "filename": name,
                "size_bytes": size,
                "already_imported": bool(record),
                "blog_id": str(record.get("blog_id", "")) if record else "",
                "slug": str(record.get("slug", "")) if record else "",
            }
        )
    return {
        "items": [item["filename"] for item in details],
        "details": details,
        "total": len(files),
        "path": str(root),
        "exists": True,
    }


@router.post("", summary="Import blog files from content directory")
async def import_blogs(
    runtime: Runtime = Depends(get_runtime),
    payload: ImportBlogFilesRequest | None = Body(default=None),
) -> ImportBlogFilesResult:
    """Import .md/.txt blog files as CMS drafts (duplicates are skipped)."""
    svc = _get_svc(runtime)
    options = payload or ImportBlogFilesRequest()
    return await svc.import_files(options.files, content_dir=options.content_dir)


@router.post("/preview", summary="Preview uploaded .md/.txt files without importing")
async def preview_uploaded_blogs(
    runtime: Runtime = Depends(get_runtime),
    files: list[UploadFile] = File(..., description="Markdown or text files"),
) -> dict:
    """Parse uploaded files server-side and report duplicates; saves nothing."""
    svc = _get_svc(runtime)
    items = []
    for upload in files:
        filename = upload.filename or "upload.md"
        content = await upload.read(svc._MAX_UPLOAD_BYTES + 1)
        try:
            preview = await svc.preview_uploaded_file_with_duplicate(filename, content)
        except Exception as exc:  # noqa: BLE001 - preview should report per-file failures
            preview = {
                "filename": filename,
                "valid": False,
                "size_bytes": len(content),
                "title": "",
                "excerpt": "",
                "category": "",
                "tags": [],
                "featured_image": "",
                "body_markdown": "",
                "word_count": 0,
                "errors": [str(exc)],
                "duplicate": False,
                "existing_blog_id": "",
                "existing_slug": "",
            }
        items.append(preview)
    return {"items": items, "total": len(items)}


@router.post("/upload", summary="Upload and import .md/.txt files as drafts")
async def upload_blogs(
    runtime: Runtime = Depends(get_runtime),
    files: list[UploadFile] = File(..., description="Markdown or text files"),
) -> ImportBlogFilesResult:
    """Import uploaded .md/.txt files as drafts with duplicate detection."""
    svc = _get_svc(runtime)
    result = ImportBlogFilesResult()
    for upload in files:
        filename = upload.filename or "upload.md"
        content = await upload.read(svc._MAX_UPLOAD_BYTES + 1)
        try:
            item = await svc.import_uploaded_file(filename, content)
        except FillipError as exc:
            item = BlogFileImportResult(
                filename=filename, status="failed", errors=[str(exc)]
            )
        except Exception as exc:  # noqa: BLE001 - per-file error reporting
            item = BlogFileImportResult(
                filename=filename,
                status="failed",
                errors=[f"Unexpected import error: {type(exc).__name__}"],
            )
        result.results.append(item)
        if item.status == "imported":
            result.imported += 1
        elif item.status == "skipped":
            result.skipped += 1
        else:
            result.failed += 1
    return result
