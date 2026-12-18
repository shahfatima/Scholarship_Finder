"""Unified LLM client with multi-model Groq fallback chain and OpenRouter :free fallback."""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from config import (
    get_groq_api_key,
    get_groq_models,
    get_openrouter_api_key,
    get_openrouter_models,
)

logger = logging.getLogger(__name__)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
DAILY_LIMIT_USER_MSG = "Daily AI limit reached, try again later"


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider request fails or returns an empty response."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: str | None = None,
        is_empty: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.is_empty = is_empty


class AllLLMProvidersFailedError(RuntimeError):
    """Raised when every Groq and OpenRouter fallback model fails."""

    def __init__(
        self,
        message: str,
        *,
        user_message: str = DAILY_LIMIT_USER_MSG,
        retry_after: str | None = None,
    ) -> None:
        super().__init__(message)
        self.user_message = user_message
        self.retry_after = retry_after


def _extract_retry_after(error_body: str = "", header_value: str | None = None) -> str | None:
    """Parse Retry-After headers or provider error text into a human-friendly wait hint."""
    if header_value and str(header_value).strip():
        raw = str(header_value).strip()
        if raw.isdigit():
            secs = int(raw)
            if secs >= 3600:
                hours = secs // 3600
                mins = (secs % 3600) // 60
                return f"{hours}h {mins}m" if mins else f"{hours}h"
            if secs >= 60:
                mins = secs // 60
                rem = secs % 60
                return f"{mins}m {rem}s" if rem else f"{mins}m"
            return f"{secs}s"
        return raw

    body_match = re.search(
        r"try again in\s+(\d+(?:h|m|s)(?:\s*\d+(?:m|s))?|\d+(?:\.\d+)?s)",
        error_body or "",
        flags=re.I,
    )
    if body_match:
        return body_match.group(1).strip()
    return None


@dataclass(frozen=True)
class ProviderSpec:
    """Connection settings for an OpenAI-compatible chat completions provider."""

    name: str
    url: str
    model: str
    api_key: str
    extra_headers: dict[str, str]
    extra_payload: dict[str, Any]


@dataclass(frozen=True)
class LLMResult:
    """Structured response metadata from an LLM completion call."""

    content: str
    provider: str
    model: str
    fallback_used: bool
    fallback_reason: str | None = None


def _call_chat_completion(
    provider: ProviderSpec,
    messages: list[dict[str, str]],
    *,
    temperature: float,
    max_tokens: int,
    timeout: int,
) -> str:
    """Send a chat completion request to an OpenAI-compatible endpoint."""
    if not provider.api_key:
        raise LLMProviderError(f"{provider.name} API key is not configured.")

    payload: dict[str, Any] = {
        "model": provider.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        **provider.extra_payload,
    }
    headers = {
        "Authorization": f"Bearer {provider.api_key}",
        "Content-Type": "application/json",
        "User-Agent": "ScholarshipFinderAI/1.0",
        **provider.extra_headers,
    }

    req = urllib.request.Request(
        provider.url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        header_retry = exc.headers.get("Retry-After") if exc.headers else None
        retry_after = _extract_retry_after(error_body, header_retry)
        raise LLMProviderError(
            f"{provider.name} ({provider.model}) HTTP {exc.code}: {error_body[:260]}",
            status_code=exc.code,
            retry_after=retry_after,
        ) from exc
    except urllib.error.URLError as exc:
        raise LLMProviderError(f"{provider.name} ({provider.model}) network error: {exc.reason}") from exc
    except Exception as exc:
        raise LLMProviderError(f"{provider.name} ({provider.model}) unexpected error: {exc}") from exc

    choices = body.get("choices") or []
    if not choices:
        raise LLMProviderError(f"{provider.name} ({provider.model}) returned no choices.", is_empty=True)

    msg = choices[0].get("message") or {}
    content = (msg.get("content") or "").strip()
    if not content:
        raise LLMProviderError(
            f"{provider.name} ({provider.model}) returned empty content.",
            is_empty=True,
        )

    return content


def _build_groq_spec(model: str, *, json_mode: bool) -> ProviderSpec:
    """Create ProviderSpec for a Groq model."""
    groq_extra: dict[str, Any] = {"reasoning_effort": "low"} if "gpt-oss" in model else {}
    if json_mode:
        groq_extra["response_format"] = {"type": "json_object"}
    return ProviderSpec(
        name="groq",
        url=GROQ_API_URL,
        model=model,
        api_key=get_groq_api_key(required=False),
        extra_headers={},
        extra_payload=groq_extra,
    )


def _build_openrouter_spec(model: str) -> ProviderSpec:
    """Create ProviderSpec for an OpenRouter specific :free model."""
    return ProviderSpec(
        name="openrouter",
        url=OPENROUTER_API_URL,
        model=model,
        api_key=get_openrouter_api_key(required=False),
        extra_headers={
            "HTTP-Referer": "http://localhost:8000",
            "X-Title": "Scholarship Finder AI - Pakistan",
        },
        extra_payload={},
    )


def generate_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    timeout: int = 35,
    json_mode: bool = False,
    force_fallback: bool = False,
) -> LLMResult:
    """Try Groq model chain first, then OpenRouter :free model chain with empty-response retries."""
    groq_models = get_groq_models()
    openrouter_models = get_openrouter_models()

    errors: list[str] = []
    retry_after_hints: list[str] = []

    if force_fallback:
        errors.append("Forced fallback to OpenRouter for testing.")
    else:
        for idx, model in enumerate(groq_models):
            spec = _build_groq_spec(model, json_mode=json_mode)
            try:
                text = _call_chat_completion(
                    spec,
                    messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=timeout,
                )
                return LLMResult(
                    content=text,
                    provider="groq",
                    model=model,
                    fallback_used=idx > 0,
                    fallback_reason="; ".join(errors) if errors else None,
                )
            except LLMProviderError as exc:
                errors.append(str(exc))
                if exc.retry_after:
                    retry_after_hints.append(exc.retry_after)
                logger.warning("Groq model %s failed: %s", model, exc)

    # OpenRouter :free fallback chain; retry once on empty response before moving to next :free model.
    or_max_tokens = max(max_tokens, 512)
    for model in openrouter_models:
        spec = _build_openrouter_spec(model)
        for attempt in range(2):
            try:
                text = _call_chat_completion(
                    spec,
                    messages,
                    temperature=temperature,
                    max_tokens=or_max_tokens,
                    timeout=timeout,
                )
                return LLMResult(
                    content=text,
                    provider="openrouter",
                    model=model,
                    fallback_used=True,
                    fallback_reason="; ".join(errors) if errors else None,
                )
            except LLMProviderError as exc:
                errors.append(str(exc))
                if exc.retry_after:
                    retry_after_hints.append(exc.retry_after)
                logger.warning("OpenRouter model %s failed (attempt %d): %s", model, attempt + 1, exc)
                if exc.is_empty and attempt == 0:
                    continue
                break

    # If Groq failed solely due to a brief per-minute TPM cooldown (< 16s), wait once and retry primary Groq.
    if not force_fallback:
        for hint in retry_after_hints:
            sec_match = re.fullmatch(r"(\d+(?:\.\d+)?)s", hint.strip(), flags=re.I)
            if sec_match and float(sec_match.group(1)) <= 15.0:
                time.sleep(float(sec_match.group(1)) + 0.5)
                primary_spec = _build_groq_spec(groq_models[0], json_mode=json_mode)
                try:
                    text = _call_chat_completion(
                        primary_spec,
                        messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=timeout,
                    )
                    return LLMResult(
                        content=text,
                        provider="groq",
                        model=primary_spec.model,
                        fallback_used=False,
                    )
                except LLMProviderError as retry_exc:
                    errors.append(str(retry_exc))
                    if retry_exc.retry_after:
                        retry_after_hints.append(retry_exc.retry_after)
                break

    retry_hint = retry_after_hints[-1] if retry_after_hints else None
    user_msg = (
        f"{DAILY_LIMIT_USER_MSG} (Retry after: {retry_hint})"
        if retry_hint
        else DAILY_LIMIT_USER_MSG
    )
    raise AllLLMProvidersFailedError(
        f"{user_msg}. Details: {' | '.join(errors[-3:])}",
        user_message=user_msg,
        retry_after=retry_hint,
    )
