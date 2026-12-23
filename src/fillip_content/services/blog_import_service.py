"""Import finished Markdown/TXT blog files from ``content/blogs`` as CMS drafts.

Files are read-only inputs: they are never modified or deleted. Markdown files
may start with a small YAML-like frontmatter block supporting ``title``,
``excerpt``, ``category``, ``tags`` and ``featured_image`` (no YAML dependency).
Missing fields are derived conservatively from the content or filename without
inventing article text.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path
from typing import Any

from fillip_content.config.settings import Settings
from fillip_content.errors import ContentValidationError, FillipError
from fillip_content.integrations.storage.blog_imports import BlogImportStore
from fillip_content.schemas.blog import BlogInput
from fillip_content.schemas.blog_import import (
    BlogFileImportResult,
    ImportBlogFilesResult,
)
from fillip_content.services.blog_service import BlogService
from fillip_content.utils.logging import get_logger
from fillip_content.utils.text import fit_text, strip_markup

log = get_logger("blog_import")

_SUPPORTED_EXTENSIONS = {".md", ".txt"}
_FRONTMATTER_LINE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
_H1 = re.compile(r"(?m)^\s{0,3}#\s+(.+?)\s*#*\s*$")


def _parse_scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        inner = value[1:-1]
        if value[0] == '"':
            inner = (
                inner.replace('\\"', '"')
                .replace("\\n", "\n")
                .replace("\\t", "\t")
                .replace("\\\\", "\\")
            )
        else:
            inner = inner.replace("''", "'")
        return inner.strip()
    return value


def _parse_list(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        parts: list[str] = []
        current: list[str] = []
        quote: str | None = None
        for char in inner:
            if quote:
                current.append(char)
                if char == quote:
                    quote = None
            elif char in ("'", '"'):
                quote = char
                current.append(char)
            elif char == ",":
                parts.append("".join(current).strip())
                current = []
            else:
                current.append(char)
        if current:
            parts.append("".join(current).strip())
        return [
            item
            for part in parts
            if (item := _parse_scalar(part).strip())
        ]
    parsed = _parse_scalar(value)
    if not parsed:
        return []
    if "," in parsed:
        return [part.strip() for part in parsed.split(",") if part.strip()]
    return [parsed]


def _parse_frontmatter_block(text: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        if raw[:1].isspace() or raw.lstrip().startswith("- "):
            raise ContentValidationError(
                f"Malformed frontmatter line: {raw.strip()[:80]}"
            )
        match = _FRONTMATTER_LINE.match(raw)
        if not match:
            raise ContentValidationError(
                f"Malformed frontmatter line: {raw.strip()[:80]}"
            )
        key = match.group(1).strip().lower()
        value = match.group(2).strip()
        i += 1
        if value in ("", "|", "|-", ">", ">-"):
            block: list[str] = []
            while i < len(lines):
                nxt = lines[i]
                if not nxt.strip():
                    j = i + 1
                    while j < len(lines) and not lines[j].strip():
                        j += 1
                    if j < len(lines) and (
                        lines[j][:1].isspace() or lines[j].lstrip().startswith("- ")
                    ):
                        block.append("")
                        i += 1
                        continue
                    break
                if nxt[:1].isspace() or nxt.lstrip().startswith("- "):
                    block.append(nxt)
                    i += 1
                else:
                    break
            list_items: list[str] = []
            scalar_lines: list[str] = []
            for line in block:
                stripped_line = line.strip()
                if not stripped_line:
                    continue
                if stripped_line.startswith("- "):
                    parsed_item = _parse_scalar(stripped_line[2:].strip())
                    if parsed_item:
                        list_items.append(parsed_item)
                else:
                    scalar_lines.append(stripped_line)
            if list_items:
                data[key] = list_items
            elif value in ("|", "|-"):
                data[key] = "\n".join(line.strip() for line in block).strip()
            else:
                data[key] = " ".join(scalar_lines).strip()
        elif key == "tags":
            data[key] = _parse_list(value)
        else:
            data[key] = _parse_scalar(value)
    return data


def _split_document(text: str) -> tuple[dict[str, Any], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    closing = None
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            closing = index
            break
    if closing is None:
        raise ContentValidationError(
            "Malformed frontmatter: missing closing '---' delimiter."
        )
    front = _parse_frontmatter_block("".join(lines[1:closing]))
    return front, "".join(lines[closing + 1 :])


def _derive_title(
    front: dict[str, Any], body: str, path: Path, *, is_markdown: bool
) -> str:
    explicit = str(front.get("title", "") or "").strip()
    if explicit:
        return fit_text(" ".join(explicit.split()), 200)
    if body.strip():
        if is_markdown:
            heading = _H1.search(body)
            if heading:
                candidate = strip_markup(heading.group(1)).strip()
                if candidate:
                    return fit_text(" ".join(candidate.split()), 200)
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped or (is_markdown and stripped.startswith("```")):
                continue
            candidate = strip_markup(stripped).strip()
            if candidate:
                return fit_text(" ".join(candidate.split()), 200)
    stem = path.stem.replace("_", " ").replace("-", " ").strip()
    if not stem:
        return ""
    words: list[str] = []
    for word in stem.split():
        if word.isupper() and len(word) > 1:
            words.append(word)
        else:
            words.append(word[:1].upper() + word[1:])
    return " ".join(words)


def _derive_excerpt(front: dict[str, Any], body: str, *, title: str = "") -> str:
    explicit = str(front.get("excerpt", "") or "").strip()
    if explicit:
        return explicit
    if not body.strip():
        return ""
    body_lines = body.splitlines()
    start = 0
    if title:
        first_index = next(
            (index for index, line in enumerate(body_lines) if line.strip()),
            None,
        )
        if first_index is not None:
            first_text = _normalize_plain(body_lines[first_index])
            if first_text == title and any(
                line.strip() for line in body_lines[first_index + 1 :]
            ):
                # A plain-text file often starts with its own title line; use
                # the first actual paragraph as the excerpt instead.
                start = first_index + 1
    paragraph: list[str] = []
    in_code = False
    for line in body_lines[start:]:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not stripped:
            if paragraph:
                break
            continue
        if stripped.startswith("#"):
            if paragraph:
                break
            continue
        if stripped in ("---", "***"):
            if paragraph:
                break
            continue
        paragraph.append(stripped)
    if not paragraph:
        for line in body_lines[start:]:
            stripped = line.strip()
            if stripped and not stripped.startswith("```"):
                paragraph.append(stripped)
                break
    candidate = strip_markup(" ".join(paragraph))
    return fit_text(" ".join(candidate.split()), 200)


def _normalize_plain(value: str) -> str:
    return " ".join(strip_markup(value).split())


def parse_blog_document(
    text: str, *, path: Path, is_markdown: bool
) -> dict[str, Any]:
    """Parse one Markdown/TXT document into BlogInput-compatible fields."""
    if is_markdown:
        front, body = _split_document(text)
    else:
        front, body = {}, text
    title = _derive_title(front, body, path, is_markdown=is_markdown)
    excerpt = _derive_excerpt(front, body, title=title)
    category_raw = front.get("category", "")
    category = (
        " ".join(str(category_raw).split())
        if not isinstance(category_raw, list)
        else ", ".join(str(item).strip() for item in category_raw if str(item).strip())
    )
    tags_raw = front.get("tags", [])
    if isinstance(tags_raw, list):
        tags = [str(item).strip() for item in tags_raw if str(item).strip()]
    else:
        tags = _parse_list(str(tags_raw or ""))
    featured_raw = front.get("featured_image", "")
    featured_image = (
        str(featured_raw).strip() if not isinstance(featured_raw, list) else ""
    )
    return {
        "title": title,
        "body_markdown": body,
        "excerpt": excerpt,
        "content_format": "markdown",
        "category": category,
        "tags": tags,
        "featured_image": featured_image,
        "alt_text": title if featured_image else "",
        # Conservative SEO defaults derived only from existing metadata/content.
        "meta_title": title,
        "meta_description": excerpt,
        "focus_keyword": title,
    }


class BlogImportService:
    def __init__(
        self,
        settings: Settings,
        blog_service: BlogService,
        store: BlogImportStore,
    ) -> None:
        self.settings = settings
        self.blog_service = blog_service
        self.store = store
        self._lock = asyncio.Lock()

    def _root(self, content_dir: str = "") -> Path:
        raw = content_dir.strip() or self.settings.blog_import_dir
        return Path(raw).expanduser().resolve()

    def _all_files(self, root: Path) -> list[Path]:
        files = [
            path
            for path in root.rglob("*")
            if path.is_file()
            and path.suffix.lower() in _SUPPORTED_EXTENSIONS
            and not any(part.startswith(".") for part in path.relative_to(root).parts)
        ]
        files.sort(key=lambda path: path.relative_to(root).as_posix().lower())
        return files

    def _resolve_selected(self, root: Path, requested: str) -> Path:
        candidate = Path(requested).expanduser()
        if candidate.is_absolute():
            return candidate.resolve()
        joined = root / candidate
        if joined.exists():
            return joined.resolve()
        return (Path.cwd() / candidate).resolve()

    def _registry_key(self, root: Path, path: Path) -> str:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            return str(path.resolve())

    def _display_name(self, root: Path, path: Path) -> str:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            return path.name

    # ------------------------------------------------------------ uploads (API)

    _MAX_UPLOAD_BYTES = 2 * 1024 * 1024

    @staticmethod
    def _safe_upload_name(filename: str) -> str:
        raw = (filename or "").strip().replace("\\", "/")
        name = Path(raw).name.strip()
        if not name or name in (".", ".."):
            raise ContentValidationError("An uploaded file needs a filename.")
        if Path(name).suffix.lower() not in _SUPPORTED_EXTENSIONS:
            raise ContentValidationError(
                "Unsupported file type. Only .md and .txt files can be imported."
            )
        return name

    def _decode_upload(self, filename: str, content: bytes) -> str:
        if not content:
            raise ContentValidationError(f"Uploaded file '{filename}' is empty.")
        if len(content) > self._MAX_UPLOAD_BYTES:
            raise ContentValidationError(
                f"Uploaded file '{filename}' is too large "
                f"(max {self._MAX_UPLOAD_BYTES // (1024 * 1024)} MB)."
            )
        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ContentValidationError(
                f"File '{filename}' is not valid UTF-8 text."
            ) from exc

    def preview_uploaded_file(
        self, filename: str, content: bytes
    ) -> dict[str, Any]:
        """Parse an uploaded file without saving anything to the CMS."""
        name = self._safe_upload_name(filename)
        text = self._decode_upload(name, content)
        is_markdown = Path(name).suffix.lower() == ".md"
        fields = parse_blog_document(text, path=Path(name), is_markdown=is_markdown)
        return {
            "filename": name,
            "valid": True,
            "size_bytes": len(content),
            "title": fields.get("title", ""),
            "excerpt": fields.get("excerpt", ""),
            "category": fields.get("category", ""),
            "tags": fields.get("tags", []),
            "featured_image": fields.get("featured_image", ""),
            "body_markdown": fields.get("body_markdown", ""),
            "word_count": len(str(fields.get("body_markdown", "")).split()),
            "errors": [],
        }

    async def preview_uploaded_file_with_duplicate(
        self, filename: str, content: bytes
    ) -> dict[str, Any]:
        """Preview an upload and report whether the same file was imported."""
        name = self._safe_upload_name(filename)
        digest = hashlib.sha256(content).hexdigest()
        preview = {
            "filename": name,
            "valid": False,
            "size_bytes": len(content),
            "title": "",
            "excerpt": "",
            "category": "",
            "tags": [],
            "featured_image": "",
            "body_markdown": "",
            "word_count": 0,
            "errors": [],
            "duplicate": False,
            "existing_blog_id": "",
            "existing_slug": "",
        }
        try:
            parsed = self.preview_uploaded_file(name, content)
            preview.update(parsed)
            preview["valid"] = True
        except (ContentValidationError, ValueError) as exc:
            preview["errors"] = [str(exc)]
            return preview
        records = await self.store.list_imports()
        existing = records.get(f"upload:{name.lower()}") or next(
            (
                record
                for record in records.values()
                if record.get("content_sha256") == digest
            ),
            None,
        )
        if existing:
            preview["duplicate"] = True
            preview["existing_blog_id"] = str(existing.get("blog_id", ""))
            preview["existing_slug"] = str(existing.get("slug", ""))
        return preview

    async def import_uploaded_file(
        self, filename: str, content: bytes
    ) -> BlogFileImportResult:
        """Import one uploaded .md/.txt file as a CMS draft (never publishes)."""
        name = self._safe_upload_name(filename)
        key = f"upload:{name.lower()}"
        async with self._lock:
            records = await self.store.list_imports()
            digest = hashlib.sha256(content).hexdigest()
            existing = records.get(key)
            if existing is None:
                existing = next(
                    (
                        record
                        for record in records.values()
                        if record.get("content_sha256") == digest
                    ),
                    None,
                )
            if existing:
                return BlogFileImportResult(
                    filename=name,
                    blog_id=str(existing.get("blog_id", "")),
                    slug=str(existing.get("slug", "")),
                    status="skipped",
                    warnings=[
                        "This file was already imported; the existing draft was kept."
                    ],
                )
            try:
                text = self._decode_upload(name, content)
                is_markdown = Path(name).suffix.lower() == ".md"
                fields = parse_blog_document(
                    text, path=Path(name), is_markdown=is_markdown
                )
                blog_input = BlogInput.model_validate(fields)
                blog = await self.blog_service.save_draft(
                    blog_input, idempotency_key=f"import-upload:{key}"
                )
            except FillipError as exc:
                return BlogFileImportResult(
                    filename=name, status="failed", errors=[str(exc)]
                )
            except ValueError as exc:
                return BlogFileImportResult(
                    filename=name,
                    status="failed",
                    errors=[f"Invalid blog content: {exc}"],
                )
            await self.store.record_import(
                key,
                filename=name,
                blog_id=blog.id,
                slug=blog.slug,
                content_sha256=digest,
            )
            log.info("Imported uploaded %s as draft %s (%s)", name, blog.id, blog.slug)
            return BlogFileImportResult(
                filename=name,
                blog_id=blog.id,
                slug=blog.slug,
                status="imported",
            )

    async def import_files(
        self, files: list[str] | None = None, *, content_dir: str = ""
    ) -> ImportBlogFilesResult:
        root = self._root(content_dir)
        if not root.exists():
            raise ContentValidationError(
                f"Blog import directory '{root}' does not exist. Create it and add "
                ".md or .txt files (or set BLOG_IMPORT_DIR)."
            )
        if not root.is_dir():
            raise ContentValidationError(
                f"Blog import path '{root}' is not a directory."
            )
        async with self._lock:
            result = ImportBlogFilesResult()
            if files:
                entries: list[tuple[str, Path | None, str | None]] = []
                for requested in files:
                    name = str(requested).strip()
                    if not name:
                        continue
                    path = self._resolve_selected(root, name)
                    if not path.exists() or not path.is_file():
                        entries.append((name, None, f"File not found: {name}"))
                    elif path.suffix.lower() not in _SUPPORTED_EXTENSIONS:
                        entries.append(
                            (
                                name,
                                path,
                                "Unsupported file type. Only .md and .txt files "
                                "can be imported.",
                            )
                        )
                    else:
                        entries.append((name, path, None))
            else:
                entries = [
                    (path.relative_to(root).as_posix(), path, None)
                    for path in self._all_files(root)
                ]
            for requested, path, pre_error in entries:
                if pre_error is not None or path is None:
                    result.results.append(
                        BlogFileImportResult(
                            filename=requested,
                            status="failed",
                            errors=[pre_error or f"File not found: {requested}"],
                        )
                    )
                    result.failed += 1
                    continue
                item = await self._import_one(root, path)
                result.results.append(item)
                if item.status == "imported":
                    result.imported += 1
                elif item.status == "skipped":
                    result.skipped += 1
                else:
                    result.failed += 1
            return result

    async def _import_one(self, root: Path, path: Path) -> BlogFileImportResult:
        display = self._display_name(root, path)
        key = self._registry_key(root, path)
        existing = await self.store.get_import(key)
        if existing:
            return BlogFileImportResult(
                filename=display,
                blog_id=str(existing.get("blog_id", "")),
                slug=str(existing.get("slug", "")),
                status="skipped",
                warnings=["File was already imported; existing draft was kept."],
            )
        try:
            raw = path.read_bytes()
        except OSError as exc:
            return BlogFileImportResult(
                filename=display,
                status="failed",
                errors=[f"Could not read file: {exc}"],
            )
        digest = hashlib.sha256(raw).hexdigest()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            return BlogFileImportResult(
                filename=display,
                status="failed",
                errors=[f"File is not valid UTF-8 text: {exc}"],
            )
        is_markdown = path.suffix.lower() == ".md"
        try:
            fields = parse_blog_document(text, path=path, is_markdown=is_markdown)
            blog_input = BlogInput.model_validate(fields)
            blog = await self.blog_service.save_draft(
                blog_input,
                idempotency_key=f"import-file:{key}",
            )
        except FillipError as exc:
            return BlogFileImportResult(
                filename=display,
                status="failed",
                errors=[str(exc)],
            )
        except ValueError as exc:
            return BlogFileImportResult(
                filename=display,
                status="failed",
                errors=[f"Invalid blog content: {exc}"],
            )
        await self.store.record_import(
            key,
            filename=display,
            blog_id=blog.id,
            slug=blog.slug,
            content_sha256=digest,
        )
        log.info("Imported %s as draft %s (%s)", display, blog.id, blog.slug)
        return BlogFileImportResult(
            filename=display,
            blog_id=blog.id,
            slug=blog.slug,
            status="imported",
        )
