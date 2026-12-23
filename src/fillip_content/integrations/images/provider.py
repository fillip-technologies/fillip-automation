"""Provider-independent image generation over a configurable HTTP endpoint.

Two request shapes are supported through the same validated pipeline:

* Generic providers: POST ``IMAGE_PROVIDER_API_URL`` with
  ``{"prompt": str, "width": int, "height": int}`` and an optional Bearer token.
* OpenAI Images: ``IMAGE_PROVIDER=openai`` with ``OPENAI_API_KEY`` posts to
  ``/v1/images/generations`` using OpenAI's ``model``/``size`` fields.

Both accept ``{"url": "https://..."}``, ``{"b64_json": "..."}`` or
``{"image_base64": "...", "mime_type": "image/png"}``. OpenAI-style
``{"data": [{"b64_json": ...}]}`` responses are also accepted. Only PNG/JPEG/WebP
up to ``IMAGE_MAX_BYTES`` are accepted.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from dataclasses import dataclass
from typing import Any

import httpx

from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError, ProviderError

_ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp"}


@dataclass
class GeneratedImage:
    content: bytes
    mime_type: str
    prompt: str
    provider: str


def _sniff_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


class ImageProvider:
    name: str

    async def generate(
        self, prompt: str, *, width: int = 1200, height: int = 630
    ) -> GeneratedImage:
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


class HttpImageProvider(ImageProvider):
    """Generic image endpoint using the documented prompt/width/height contract."""

    def __init__(
        self,
        *,
        name: str,
        api_url: str,
        api_key: str = "",
        timeout: float = 60.0,
        max_bytes: int = 8 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name or "http"
        self._api_url = api_url
        self._api_key = api_key
        self._max_bytes = max_bytes
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def _download(self, url: str) -> tuple[bytes, str]:
        try:
            response = await self._client.get(url, follow_redirects=True)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Image provider '{self.name}' image download failed: "
                f"{type(exc).__name__}."
            ) from exc
        if response.status_code >= 400:
            raise ProviderError(
                f"Image provider '{self.name}' image URL returned HTTP "
                f"{response.status_code}."
            )
        mime = response.headers.get("content-type", "").split(";")[0].strip()
        return response.content, mime

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = await self._client.post(
                self._api_url, json=payload, headers=headers
            )
            if response.status_code == 429:
                retry_after = response.headers.get("retry-after", "")
                try:
                    delay = min(float(retry_after), 30.0)
                except (TypeError, ValueError):
                    delay = 1.0
                await asyncio.sleep(max(0.0, delay))
                response = await self._client.post(
                    self._api_url, json=payload, headers=headers
                )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Image provider '{self.name}' request failed: "
                f"{type(exc).__name__}. Check IMAGE_PROVIDER_API_URL and network."
            ) from exc
        if response.status_code in (401, 403):
            raise ProviderError(
                f"Image provider '{self.name}' rejected the API key "
                f"(HTTP {response.status_code}). Check the image API key."
            )
        if response.status_code == 429:
            raise ProviderError(
                f"Image provider '{self.name}' rate limit reached (HTTP 429). "
                "Retry later."
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"Image provider '{self.name}' returned HTTP "
                f"{response.status_code}: {response.text[:200]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"Image provider '{self.name}' returned non-JSON content."
            ) from exc
        if not isinstance(payload, dict):
            raise ProviderError(
                f"Image provider '{self.name}' returned an invalid body."
            )
        return payload

    async def _decode_payload(
        self, payload: dict[str, Any], *, prompt: str
    ) -> GeneratedImage:
        item: Any = payload
        if isinstance(payload.get("data"), list):
            if not payload["data"]:
                raise ProviderError(f"Image provider '{self.name}' returned no image.")
            item = payload["data"][0]
        if not isinstance(item, dict):
            raise ProviderError(f"Image provider '{self.name}' returned an invalid body.")

        declared_mime = str(item.get("mime_type") or item.get("mime") or "")
        encoded = item.get("b64_json") or item.get("image_base64")
        url = item.get("url")
        content: bytes
        mime: str

        if encoded:
            encoded = str(encoded)
            if encoded.startswith("data:") and "," in encoded:
                header, encoded = encoded.split(",", 1)
                if ";" in header:
                    declared_mime = header[5:].split(";")[0] or declared_mime
            try:
                content = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ProviderError(
                    f"Image provider '{self.name}' returned invalid base64 data."
                ) from exc
            mime = declared_mime or _sniff_mime(content)
        elif url:
            content, mime = await self._download(str(url))
            mime = declared_mime or mime or _sniff_mime(content)
        else:
            raise ProviderError(
                f"Image provider '{self.name}' response must contain 'url', "
                "'b64_json' or 'image_base64'."
            )

        if not content:
            raise ProviderError(f"Image provider '{self.name}' returned an empty image.")
        if len(content) > self._max_bytes:
            raise ProviderError(
                f"Generated image is {len(content)} bytes, above the "
                f"{self._max_bytes}-byte IMAGE_MAX_BYTES limit."
            )
        if mime not in _ALLOWED_MIME:
            raise ProviderError(
                f"Image provider '{self.name}' returned unsupported MIME type "
                f"'{mime or 'unknown'}'. Allowed: {', '.join(sorted(_ALLOWED_MIME))}."
            )
        return GeneratedImage(
            content=content, mime_type=mime, prompt=prompt, provider=self.name
        )

    async def generate(
        self, prompt: str, *, width: int = 1200, height: int = 630
    ) -> GeneratedImage:
        payload = await self._post(
            {"prompt": prompt, "width": width, "height": height}
        )
        return await self._decode_payload(payload, prompt=prompt)

    async def aclose(self) -> None:
        await self._client.aclose()


class OpenAIImageProvider(HttpImageProvider):
    """OpenAI Images API adapter using the existing provider pipeline.

    OpenAI does not accept arbitrary pixel dimensions. The requested aspect ratio
    is mapped to a size supported by the configured model (``gpt-image-1`` or a
    ``dall-e-*`` model), or ``OPENAI_IMAGE_SIZE`` can set one explicitly.
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-image-1",
        size: str = "",
        base_url: str = "https://api.openai.com/v1",
        api_url: str = "",
        timeout: float = 60.0,
        max_bytes: int = 8 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if api_url.strip():
            resolved_url = api_url.strip().rstrip("/")
            if not resolved_url.endswith("/images/generations"):
                resolved_url += "/images/generations"
        else:
            resolved_url = base_url.strip().rstrip("/")
            if not resolved_url.endswith("/images/generations"):
                resolved_url += "/images/generations"
        super().__init__(
            name="openai",
            api_url=resolved_url,
            api_key=api_key,
            timeout=timeout,
            max_bytes=max_bytes,
            transport=transport,
        )
        self._model = (model or "gpt-image-1").strip()
        self._size = (size or "").strip()

    def _size_for(self, width: int, height: int) -> str:
        if self._size:
            return self._size
        model = self._model.lower()
        if model.startswith("dall-e-2"):
            return "1024x1024"
        if width > height:
            return "1792x1024" if model.startswith("dall-e-3") else "1536x1024"
        if height > width:
            return "1024x1792" if model.startswith("dall-e-3") else "1024x1536"
        return "1024x1024"

    async def generate(
        self, prompt: str, *, width: int = 1200, height: int = 630
    ) -> GeneratedImage:
        payload: dict[str, Any] = {
            "model": self._model,
            "prompt": prompt,
            "size": self._size_for(width, height),
            "n": 1,
        }
        # gpt-image-1 always returns base64 and rejects response_format.
        if self._model.lower().startswith("dall-e"):
            payload["response_format"] = "b64_json"
        response = await self._post(payload)
        return await self._decode_payload(response, prompt=prompt)


class MagnificImageProvider(HttpImageProvider):
    """Magnific AI image enhancement/upscaling API adapter.

    The Magnific API enhances and upscales images using AI.
    It accepts a prompt and an image (via URL or base64), and returns
    an enhanced version suitable for use as a featured image.

    Magnific API docs: https://magnific.ai/docs
    """

    def __init__(
        self,
        *,
        name: str,
        api_url: str,
        api_key: str,
        timeout: float = 60.0,
        max_bytes: int = 8 * 1024 * 1024,
    ) -> None:
        self.name = name or "magnific"
        self._client = httpx.AsyncClient(timeout=timeout, follow_redirects=True)
        self._api_url = api_url.rstrip("/")
        self._api_key = api_key
        self._max_bytes = max_bytes

    async def aclose(self) -> None:
        await self._client.aclose()

    async def generate(self, prompt: str, *, width: int = 1200, height: int = 630) -> GeneratedImage:
        # Magnific expects an image source (URL or base64) and a prompt.
        # The generic contract {"prompt": prompt, "width": width, "height": height}
        # is not sufficient for Magnific; users must provide an image source.
        raise ProviderError(
            "Magnific image enhancement requires an image source. "
            "Use `enhance_from_url()` with a valid image URL, or configure "
            "a different image provider."
        )

    async def enhance_from_url(self, image_url: str, prompt: str = "") -> GeneratedImage:
        """Enhance an existing image from a URL via the Magnific API."""
        payload: dict[str, Any] = {
            "image_url": image_url,
            "prompt": prompt or "Featured image enhancement for a technology blog post",
        }
        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = await self._client.post(
                f"{self._api_url}/enhance", json=payload, headers=headers
            )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Magnific image enhancement request failed: {type(exc).__name__}."
            ) from exc
        if response.status_code >= 400:
            raise ProviderError(
                f"Magnific image enhancement returned HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            result = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"Magnific returned non-JSON content: {response.text[:200]}"
            ) from exc
        # Decode using the existing decoder (expects b64_json or url return)
        return await self._decode_payload(result, prompt=prompt)


class GeminiImageProvider(ImageProvider):
    """Gemini image generation adapter using the official Generative Language API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash-image",
        timeout: float = 60.0,
        max_bytes: int = 8 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = "gemini"
        self._api_key = api_key
        self._model = (model or "gemini-2.5-flash-image").strip()
        self._max_bytes = max_bytes
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def generate(
        self, prompt: str, *, width: int = 1200, height: int = 630
    ) -> GeneratedImage:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:generateContent?key={self._api_key}"
        )
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        try:
            response = await self._client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Image provider 'gemini' request failed: {type(exc).__name__}."
            ) from exc
        if response.status_code in (401, 403):
            raise ProviderError(
                f"Image provider 'gemini' rejected the API key (HTTP {response.status_code})."
            )
        if response.status_code == 429:
            raise ProviderError("Image provider 'gemini' rate limit reached (HTTP 429). Retry later.")
        if response.status_code >= 400:
            raise ProviderError(
                f"Image provider 'gemini' returned HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError("Image provider 'gemini' returned non-JSON content.") from exc
        parts = []
        candidates = data.get("candidates") or []
        if candidates and isinstance(candidates[0], dict):
            content = candidates[0].get("content") or {}
            parts = content.get("parts") or []
        inline = None
        for part in parts:
            if isinstance(part, dict) and "inlineData" in part:
                inline = part["inlineData"]
                break
        if not isinstance(inline, dict) or not inline.get("data"):
            raise ProviderError("Image provider 'gemini' returned no image.")
        import base64
        try:
            content_bytes = base64.b64decode(inline["data"], validate=True)
        except Exception as exc:
            raise ProviderError("Image provider 'gemini' returned invalid base64 data.") from exc
        mime = inline.get("mimeType") or "image/png"
        if len(content_bytes) > self._max_bytes:
            raise ProviderError(f"Generated image is {len(content_bytes)} bytes, above limit.")
        if mime not in _ALLOWED_MIME:
            raise ProviderError(f"Image provider 'gemini' returned unsupported MIME type '{mime}'.")
        return GeneratedImage(content=content_bytes, mime_type=mime, prompt=prompt, provider=self.name)

    async def aclose(self) -> None:
        await self._client.aclose()
def build_image_provider(settings: Settings) -> ImageProvider | None:
    provider = settings.image_provider_name
    if not provider:
        return None
    if provider == "openai":
        api_key = settings.image_api_key
        if not api_key:
            raise ConfigurationRequiredError(
                "IMAGE_PROVIDER=openai requires OPENAI_API_KEY "
                "(or IMAGE_PROVIDER_API_KEY)."
            )
        return OpenAIImageProvider(
            api_key=api_key,
            model=settings.openai_image_model,
            size=settings.openai_image_size,
            base_url=settings.openai_base_url,
            api_url=settings.image_provider_api_url,
            timeout=settings.image_timeout_seconds,
            max_bytes=settings.image_max_bytes,
        )
    if provider == "magnific":
        api_key = settings.magnificent_api_key.get_secret_value().strip()
        if not api_key:
            raise ConfigurationRequiredError(
                "IMAGE_PROVIDER=magnific requires MAGNIFIC_API_KEY."
            )
        base_url = settings.magnificent_base_url or "https://api.magnific.ai"
        return MagnificImageProvider(
            name="magnific",
            api_url=f"{base_url.rstrip('/')}/v1/enhance",
            api_key=api_key,
            timeout=settings.image_timeout_seconds,
            max_bytes=settings.image_max_bytes,
        )
    if provider == "gemini":
        api_key = settings.image_api_key
        if not api_key:
            raise ConfigurationRequiredError(
                "IMAGE_PROVIDER=gemini requires IMAGE_PROVIDER_API_KEY."
            )
        return GeminiImageProvider(
            api_key=api_key,
            timeout=settings.image_timeout_seconds,
            max_bytes=settings.image_max_bytes,
        )
    if not settings.image_provider_api_url:
        raise ConfigurationRequiredError(
            "IMAGE_PROVIDER is set but IMAGE_PROVIDER_API_URL is missing."
        )
    return HttpImageProvider(
        name=provider,
        api_url=settings.image_provider_api_url,
        api_key=settings.image_api_key,
        timeout=settings.image_timeout_seconds,
        max_bytes=settings.image_max_bytes,
    )
