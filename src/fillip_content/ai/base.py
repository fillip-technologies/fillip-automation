"""Provider-agnostic AI interface and shared structured-output helpers.

Only one provider is active per process, selected by `AI_PROVIDER`. There is no
fallback between providers: a missing credential for the selected provider is a
configuration error.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any, TypeVar

from pydantic import BaseModel

from fillip_content.utils.logging import get_logger

ModelT = TypeVar("ModelT", bound=BaseModel)
log = get_logger("ai")

# Keywords Gemini/Ollama JSON-schema dialects do not need; removing them also
# keeps the response schema small (cheaper input, fewer rejection risks).
_UNSUPPORTED_SCHEMA_KEYS = {
    "$defs",
    "$schema",
    "$id",
    "title",
    "description",
    "default",
    "examples",
    "additionalProperties",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "pattern",
    "minItems",
    "maxItems",
    "uniqueItems",
    "multipleOf",
    "format",
    "deprecated",
}


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    requests: int = 0

    def add(self, input_tokens: int, output_tokens: int) -> None:
        self.input_tokens += int(input_tokens or 0)
        self.output_tokens += int(output_tokens or 0)
        self.requests += 1


class AIProvider(ABC):
    """Minimal contract used by all AI services."""

    provider_name: str = "unknown"
    model: str = ""

    def __init__(self) -> None:
        self._usage = TokenUsage()

    @property
    def usage(self) -> TokenUsage:
        return self._usage.model_copy()

    def reset_usage(self) -> None:
        self._usage = TokenUsage()

    def _record_usage(
        self, schema_name: str, input_tokens: int, output_tokens: int
    ) -> None:
        self._usage.add(input_tokens, output_tokens)
        log.info(
            "%s %s: %s input / %s output tokens (session total: %s/%s, %s calls)",
            self.provider_name,
            schema_name,
            int(input_tokens or 0),
            int(output_tokens or 0),
            self._usage.input_tokens,
            self._usage.output_tokens,
            self._usage.requests,
        )

    @abstractmethod
    async def generate_json(
        self,
        *,
        prompt: str,
        system: str,
        schema: type[ModelT],
        max_tokens: int | None = None,
    ) -> ModelT:
        """Make one call and return a validated Pydantic model."""

    async def aclose(self) -> None:
        return None


def clean_json_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """Convert a Pydantic JSON schema into a compact inline schema.

    Pydantic emits `$defs`/`$ref` and validation keywords that Gemini's
    `responseSchema` may reject. This inlines references, flattens nullable
    unions and drops unsupported/verbose keywords.
    """
    raw = schema.model_json_schema()
    defs = raw.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node

        if "$ref" in node:
            name = str(node["$ref"]).rsplit("/", 1)[-1]
            resolved = walk(defs.get(name, {}))
            siblings = {k: v for k, v in node.items() if k != "$ref"}
            if siblings and isinstance(resolved, dict):
                resolved = {**resolved, **walk(siblings)}
            return resolved

        for union_key in ("anyOf", "oneOf"):
            if union_key in node:
                options = node[union_key]
                non_null = [
                    option
                    for option in options
                    if not (isinstance(option, dict) and option.get("type") == "null")
                ]
                nullable = len(non_null) != len(options)
                if len(non_null) == 1:
                    resolved = walk(non_null[0])
                    if isinstance(resolved, dict) and nullable:
                        resolved["nullable"] = True
                    return resolved
                cleaned = {union_key: [walk(option) for option in options]}
                if nullable:
                    cleaned["nullable"] = True
                return cleaned

        result: dict[str, Any] = {}
        for key, value in node.items():
            if key in _UNSUPPORTED_SCHEMA_KEYS:
                continue
            if key == "properties":
                result[key] = {name: walk(item) for name, item in value.items()}
            elif key == "items":
                result[key] = walk(value)
            elif key == "type" and isinstance(value, list):
                non_null = [item for item in value if item != "null"]
                result["type"] = non_null[0] if non_null else "string"
                if "null" in value:
                    result["nullable"] = True
            else:
                result[key] = value
        return result

    cleaned = walk(raw)
    if isinstance(cleaned, dict):
        cleaned.pop("$defs", None)
        cleaned.pop("$schema", None)
    return cleaned


def parse_json_text(text: str) -> Any:
    """Parse a JSON object, tolerating Markdown fences around it."""
    value = (text or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        value = "\n".join(lines).strip()
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        start = value.find("{")
        end = value.rfind("}")
        if start != -1 and end > start:
            return json.loads(value[start : end + 1])
        raise
