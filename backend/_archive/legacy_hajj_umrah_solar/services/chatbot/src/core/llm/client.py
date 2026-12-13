"""Structured LLM client. Provider HTTP stays in this module."""

from __future__ import annotations

import copy
import json
from typing import Any

from pydantic import BaseModel, ValidationError

from backend.libs.common.logging import get_logger
from backend.services.chatbot.src.base.exceptions import LlmOutputError
from backend.services.chatbot.src.core.events.turn_log import record_llm_output
from backend.services.chatbot.src.core.llm.provider import ModelTransport

logger = get_logger(__name__)

_ATTEMPTS = 2


class LLMClient:
    """Parse and validate structured model output. Retries once."""

    def __init__(self, transport: ModelTransport) -> None:
        self._transport = transport

    async def complete_structured(
        self,
        system: str,
        user: str,
        schema: type[BaseModel],
        allowed_fields: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        """Return JSON that matches ``schema``. Raise ``LlmOutputError`` after one retry."""
        json_schema = schema.model_json_schema()
        if allowed_fields is not None:
            json_schema = _close_extracted_fields(json_schema, allowed_fields)
        system_prompt = (
            f"{system}\n\nJSON schema:\n{json.dumps(json_schema, default=str)}"
        )
        last_error: Exception | None = None
        for attempt in range(1, _ATTEMPTS + 1):
            raw = ""
            try:
                raw = await self._transport.complete_text(
                    system=system_prompt,
                    user=user,
                    schema=json_schema,
                )
                parsed = _parse_json_object(raw)
                if allowed_fields is not None:
                    parsed = _drop_unlisted_fields(parsed, allowed_fields)
                validated = schema.model_validate(parsed)
                output = validated.model_dump(mode="json")
                record_llm_output(schema.__name__, output)
                return output
            except (LlmOutputError, ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                record_llm_output(
                    schema.__name__,
                    {"error": type(exc).__name__, "raw": raw[:1500]},
                )
                logger.warning(
                    "Structured model output rejected on attempt %s",
                    attempt,
                )
            except Exception as exc:
                last_error = exc
                record_llm_output(schema.__name__, {"error": type(exc).__name__})
                logger.warning("Structured model call failed on attempt %s", attempt)
        raise LlmOutputError() from last_error


class HttpModelTransport:
    """Call the provider selected by ``LLM_PROVIDER`` in shared config."""

    def __init__(self, config: Any | None = None) -> None:
        if config is None:
            from backend.libs.common.config import get_config

            config = get_config()
        self._config = config

    async def complete_text(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> str:
        """Send one chat completion and return the raw text body."""
        if not schema.get("title"):
            raise LlmOutputError()
        provider = self._config.platform_llm.provider.strip().lower()
        if provider == "groq":
            return await self._groq(system, user)
        if provider == "gemini":
            return await self._gemini(system, user)
        if provider == "vertex":
            return await self._vertex(system, user)
        raise LlmOutputError("Model provider is not configured")

    async def _groq(self, system: str, user: str) -> str:
        settings = self._config.groq_llm
        if not settings.api_key:
            raise LlmOutputError("Model provider is not configured")
        payload = {
            "model": settings.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": settings.temperature,
            "max_tokens": settings.max_output_tokens,
            "top_p": settings.top_p,
            "response_format": {"type": "json_object"},
        }
        body = await _post_json(
            "https://api.groq.com/openai/v1/chat/completions",
            payload,
            headers={"Authorization": f"Bearer {settings.api_key}"},
            timeout_seconds=settings.timeout_seconds,
        )
        choices = body.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise LlmOutputError()
        content = (choices[0].get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise LlmOutputError()
        return content

    async def _gemini(self, system: str, user: str) -> str:
        settings = self._config.gemini_llm
        if not settings.api_key:
            raise LlmOutputError("Model provider is not configured")
        model = settings.model.removeprefix("models/")
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        payload = _gemini_payload(system, user, settings)
        body = await _post_json(
            url,
            payload,
            headers={"x-goog-api-key": settings.api_key},
            timeout_seconds=settings.timeout_seconds,
        )
        return _gemini_text(body)

    async def _vertex(self, system: str, user: str) -> str:
        settings = self._config.vertex_llm
        if not settings.project_id:
            raise LlmOutputError("Model provider is not configured")
        token = _vertex_access_token()
        model = settings.model.removeprefix("models/")
        url = (
            f"https://{settings.location}-aiplatform.googleapis.com/v1/"
            f"projects/{settings.project_id}/locations/{settings.location}/"
            f"publishers/google/models/{model}:generateContent"
        )
        payload = _gemini_payload(system, user, settings)
        body = await _post_json(
            url,
            payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout_seconds=settings.timeout_seconds,
        )
        return _gemini_text(body)


def build_llm_client(config: Any | None = None) -> LLMClient:
    """Build the structured client for the configured platform provider."""
    return LLMClient(HttpModelTransport(config))


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LlmOutputError() from exc
    if not isinstance(value, dict):
        raise LlmOutputError()
    return value


def _gemini_payload(system: str, user: str, settings: Any) -> dict[str, Any]:
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "temperature": settings.temperature,
            "maxOutputTokens": settings.max_output_tokens,
            "topP": settings.top_p,
            "responseMimeType": "application/json",
        },
    }


def _gemini_text(body: dict[str, Any]) -> str:
    candidates = body.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        raise LlmOutputError()
    parts = (candidates[0].get("content") or {}).get("parts") or []
    texts = [
        part.get("text")
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ]
    if not texts:
        raise LlmOutputError()
    return "".join(texts)


def _close_extracted_fields(
    schema: dict[str, Any],
    allowed: frozenset[str],
) -> dict[str, Any]:
    """Tell the model extracted_fields may contain only this workflow's keys."""
    closed = copy.deepcopy(schema)
    properties = closed.setdefault("properties", {})
    properties["extracted_fields"] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {name: {"title": name} for name in sorted(allowed)},
        "description": "Qualification fields for the active workflow only",
    }
    return closed


def _drop_unlisted_fields(
    parsed: dict[str, Any],
    allowed: frozenset[str],
) -> dict[str, Any]:
    """Remove invented qualification keys before schema validation."""
    fields = parsed.get("extracted_fields")
    if isinstance(fields, dict):
        parsed["extracted_fields"] = {
            key: value for key, value in fields.items() if key in allowed
        }
    corrections = parsed.get("corrections")
    if isinstance(corrections, list):
        parsed["corrections"] = [
            item
            for item in corrections
            if isinstance(item, dict) and item.get("field") in allowed
        ]
    return parsed


def _vertex_access_token() -> str:
    try:
        import google.auth
        from google.auth.transport.requests import Request
    except ImportError as exc:
        raise LlmOutputError("Model provider is not configured") from exc
    credentials, _project = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(Request())
    token = getattr(credentials, "token", None)
    if not isinstance(token, str) or not token:
        raise LlmOutputError("Model provider is not configured")
    return token


async def _post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout_seconds: float,
) -> dict[str, Any]:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise LlmOutputError("Model provider request failed") from exc
    if response.status_code >= 400:
        raise LlmOutputError("Model provider request failed")
    try:
        body = response.json()
    except json.JSONDecodeError as exc:
        raise LlmOutputError() from exc
    if not isinstance(body, dict):
        raise LlmOutputError()
    return body
