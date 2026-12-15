"""Image provider validation and media → CMS upload orchestration."""

from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest

from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError, ProviderError
from fillip_content.integrations.cms.mock.client import MockCMSClient
from fillip_content.integrations.images.provider import (
    GeneratedImage,
    HttpImageProvider,
    OpenAIImageProvider,
    build_image_provider,
)
from fillip_content.services.media_service import MediaService

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def _settings(tmp_path) -> Settings:
    return Settings(
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        mock_cms_base_url="https://mock.fillip.local",
        _env_file=None,
    )


def test_http_image_provider_accepts_base64_png() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["auth"] = request.headers.get("authorization")
            captured["body"] = request.read()
            return httpx.Response(
                200,
                json={
                    "b64_json": base64.b64encode(PNG).decode(),
                    "mime_type": "image/png",
                },
            )

        provider = HttpImageProvider(
            name="test",
            api_url="https://images.example/generate",
            api_key="secret",
            transport=httpx.MockTransport(handler),
        )
        image = await provider.generate("A clean illustration")
        assert image.content == PNG
        assert image.mime_type == "image/png"
        assert image.provider == "test"
        assert captured["auth"] == "Bearer secret"
        assert b"prompt" in captured["body"]
        await provider.aclose()

    asyncio.run(scenario())


def test_http_image_provider_rejects_unsupported_type_and_oversize() -> None:
    async def scenario() -> None:
        def gif_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "b64_json": base64.b64encode(b"GIF89a....").decode(),
                    "mime_type": "image/gif",
                },
            )

        provider = HttpImageProvider(
            name="test",
            api_url="https://images.example/generate",
            transport=httpx.MockTransport(gif_handler),
        )
        with pytest.raises(ProviderError, match="unsupported MIME"):
            await provider.generate("A clean illustration")
        await provider.aclose()

        def png_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"b64_json": base64.b64encode(PNG).decode()})

        small = HttpImageProvider(
            name="test",
            api_url="https://images.example/generate",
            max_bytes=10,
            transport=httpx.MockTransport(png_handler),
        )
        with pytest.raises(ProviderError, match="IMAGE_MAX_BYTES"):
            await small.generate("A clean illustration")
        await small.aclose()

    asyncio.run(scenario())


class FakeImageProvider:
    name = "fake"

    async def generate(self, prompt: str, *, width: int = 1200, height: int = 630):
        return GeneratedImage(content=PNG, mime_type="image/png", prompt=prompt, provider="fake")

    async def aclose(self) -> None:
        return None


def test_media_service_uploads_to_cms_with_alt_text(tmp_path) -> None:
    async def scenario() -> None:
        cms = MockCMSClient(_settings(tmp_path))
        service = MediaService(_settings(tmp_path), FakeImageProvider(), cms)
        asset = await service.generate_and_upload(
            title="AI automation for small business",
            category="AI Automation",
            focus_keyword="ai automation",
        )
        assert asset is not None
        assert asset.provider == "fake"
        assert asset.simulated is True
        assert asset.url.startswith("https://mock.fillip.local/media/")
        assert "AI automation" in asset.alt_text
        assert asset.prompt

    asyncio.run(scenario())


def test_media_service_omits_or_errors_without_provider(tmp_path) -> None:
    async def scenario() -> None:
        cms = MockCMSClient(_settings(tmp_path))
        service = MediaService(_settings(tmp_path), None, cms)
        assert await service.generate_and_upload(title="No image") is None
        with pytest.raises(ConfigurationRequiredError, match="IMAGE_PROVIDER"):
            await service.generate_and_upload(title="Required image", required=True)

    asyncio.run(scenario())


def test_openai_image_provider_uses_openai_contract() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["auth"] = request.headers.get("authorization")
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]},
            )

        provider = OpenAIImageProvider(
            api_key="sk-test",
            model="gpt-image-1",
            transport=httpx.MockTransport(handler),
        )
        image = await provider.generate("A clean editorial illustration")
        assert image.content == PNG
        assert image.mime_type == "image/png"
        assert image.provider == "openai"
        assert captured["auth"] == "Bearer sk-test"
        body = captured["body"]
        assert body["model"] == "gpt-image-1"
        assert body["size"] == "1536x1024"
        assert body["n"] == 1
        assert body["prompt"] == "A clean editorial illustration"
        assert "width" not in body and "height" not in body
        assert "response_format" not in body
        await provider.aclose()

    asyncio.run(scenario())


def test_openai_image_provider_dalle3_size_and_response_format() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]},
            )

        provider = OpenAIImageProvider(
            api_key="sk-test",
            model="dall-e-3",
            transport=httpx.MockTransport(handler),
        )
        await provider.generate("Wide image", width=1600, height=900)
        assert captured["body"]["size"] == "1792x1024"
        assert captured["body"]["response_format"] == "b64_json"
        await provider.aclose()

    asyncio.run(scenario())


def test_openai_provider_generates_and_uploads_through_media_service(tmp_path) -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]},
            )

        provider = OpenAIImageProvider(
            api_key="sk-test", transport=httpx.MockTransport(handler)
        )
        cms = MockCMSClient(_settings(tmp_path))
        service = MediaService(_settings(tmp_path), provider, cms)
        asset = await service.generate_and_upload(
            title="AI automation for small business",
            category="AI Automation",
        )
        assert asset is not None
        assert asset.provider == "openai"
        assert asset.simulated is True
        assert asset.url.startswith("https://mock.fillip.local/media/")
        assert asset.prompt
        await provider.aclose()

    asyncio.run(scenario())


def test_build_image_provider_openai_uses_openai_key() -> None:
    settings = Settings(
        image_provider="openai",
        openai_api_key="sk-test",
        _env_file=None,
    )
    settings.validate_startup()
    provider = build_image_provider(settings)
    assert isinstance(provider, OpenAIImageProvider)
    assert settings.image_configured is True
    assert provider.name == "openai"


def test_build_image_provider_openai_requires_key() -> None:
    settings = Settings(
        image_provider="openai",
        image_provider_api_key="",
        openai_api_key="",
        _env_file=None,
    )
    with pytest.raises(ConfigurationRequiredError, match="OPENAI_API_KEY"):
        settings.validate_startup()
    with pytest.raises(ConfigurationRequiredError, match="OPENAI_API_KEY"):
        build_image_provider(settings)


def test_openai_error_does_not_echo_api_key() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401, json={"error": {"message": "Incorrect API key provided"}}
            )

        provider = OpenAIImageProvider(
            api_key="sk-super-secret",
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(ProviderError) as exc_info:
            await provider.generate("A clean illustration")
        assert "sk-super-secret" not in str(exc_info.value)
        await provider.aclose()

    asyncio.run(scenario())
