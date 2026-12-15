"""Claude client: structured output, token usage and error handling (no live calls)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from fillip_content.ai.claude_client import ClaudeClient
from fillip_content.config.settings import Settings
from fillip_content.errors import ClaudeError, ConfigurationRequiredError
from fillip_content.schemas.common import CompanyProfile

PROFILE = CompanyProfile(
    name="Fillip Technologies",
    description="IT solutions provider.",
    categories=["Artificial Intelligence"],
    author_name="Fillip Technologies",
)


class StubMessages:
    def __init__(self, *, parsed=None, error: Exception | None = None) -> None:
        self.parsed = parsed
        self.error = error
        self.kwargs: dict | None = None

    async def parse(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return SimpleNamespace(
            parsed_output=self.parsed,
            usage=SimpleNamespace(input_tokens=120, output_tokens=45),
        )


class StubAnthropic:
    def __init__(self, messages: StubMessages) -> None:
        self.messages = messages


def _settings() -> Settings:
    return Settings(
        anthropic_api_key="test-key",
        anthropic_model="claude-test",
        anthropic_max_tokens=1234,
        _env_file=None,
    )


def test_structured_output_and_token_usage() -> None:
    messages = StubMessages(parsed=PROFILE)
    client = ClaudeClient(_settings(), client=StubAnthropic(messages))

    result = asyncio.run(
        client.generate_json(prompt="hello", system="system", schema=CompanyProfile)
    )

    assert result == PROFILE
    assert client.usage.input_tokens == 120
    assert client.usage.output_tokens == 45
    assert client.usage.requests == 1
    assert messages.kwargs is not None
    assert messages.kwargs["model"] == "claude-test"
    assert messages.kwargs["max_tokens"] == 1234
    assert messages.kwargs["output_format"] is CompanyProfile
    assert messages.kwargs["messages"] == [{"role": "user", "content": "hello"}]


def test_dict_response_is_validated() -> None:
    messages = StubMessages(parsed=PROFILE.model_dump())
    client = ClaudeClient(_settings(), client=StubAnthropic(messages))
    result = asyncio.run(
        client.generate_json(prompt="hello", system="system", schema=CompanyProfile)
    )
    assert isinstance(result, CompanyProfile)


def test_malformed_response_raises_claude_error() -> None:
    messages = StubMessages(parsed={"name": "only a name"})
    client = ClaudeClient(_settings(), client=StubAnthropic(messages))
    with pytest.raises(ClaudeError, match="malformed"):
        asyncio.run(
            client.generate_json(prompt="hello", system="system", schema=CompanyProfile)
        )


def test_auth_error_is_friendly_and_does_not_leak_key() -> None:
    class AuthenticationError(Exception):
        status_code = 401

    client = ClaudeClient(
        _settings(), client=StubAnthropic(StubMessages(error=AuthenticationError("boom")))
    )
    with pytest.raises(ClaudeError) as exc_info:
        asyncio.run(
            client.generate_json(prompt="hello", system="system", schema=CompanyProfile)
        )
    message = str(exc_info.value)
    assert "authentication failed" in message.lower()
    assert "test-key" not in message


def test_missing_api_key_raises_configuration_error() -> None:
    settings = Settings(anthropic_api_key="", _env_file=None)
    with pytest.raises(ConfigurationRequiredError, match="ANTHROPIC_API_KEY"):
        ClaudeClient(settings)
