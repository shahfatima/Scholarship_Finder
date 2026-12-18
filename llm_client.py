"""Unified LLM client with Groq primary provider and OpenRouter automatic fallback."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from config import (
    get_groq_api_key,
    get_groq_model,
    get_openrouter_api_key,
    get_openrouter_model,
)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider request fails or returns an empty response."""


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
        raise LLMProviderError(
            f"{provider.name} HTTP {exc.code}: {error_body[:300]}"
        ) from exc
    except urllib.error.URLError as exc:
        raise LLMProviderError(f"{provider.name} network error: {exc.reason}") from exc
    except Exception as exc:
        raise LLMProviderError(f"{provider.name} unexpected error: {exc}") from exc

    choices = body.get("choices") or []
    if not choices:
        raise LLMProviderError(f"{provider.name} returned no choices.")

    content = (choices[0].get("message") or {}).get("content") or ""
    content = content.strip()
    if not content:
        raise LLMProviderError(f"{provider.name} returned empty content.")

    return content


def generate_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    timeout: int = 35,
    json_mode: bool = False,
    force_fallback: bool = False,
) -> LLMResult:
    """Call Groq first; automatically fall back to OpenRouter on failure or rate limits."""
    groq_model = get_groq_model()
    groq_extra: dict[str, Any] = {"reasoning_effort": "low"} if "gpt-oss" in groq_model else {}
    if json_mode:
        groq_extra["response_format"] = {"type": "json_object"}
    groq_spec = ProviderSpec(
        name="groq",
        url=GROQ_API_URL,
        model=groq_model,
        api_key=get_groq_api_key(required=False),
        extra_headers={},
        extra_payload=groq_extra,
    )
    openrouter_spec = ProviderSpec(
        name="openrouter",
        url=OPENROUTER_API_URL,
        model=get_openrouter_model(),
        api_key=get_openrouter_api_key(required=False),
        extra_headers={
            "HTTP-Referer": "http://localhost:8000",
            "X-Title": "Scholarship Finder AI - Pakistan",
        },
        extra_payload={},
    )

    fallback_reason: str | None = None

    if force_fallback:
        fallback_reason = "Forced fallback to OpenRouter for testing."
    else:
        try:
            text = _call_chat_completion(
                groq_spec,
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=timeout,
            )
            return LLMResult(
                content=text,
                provider="groq",
                model=groq_spec.model,
                fallback_used=False,
            )
        except LLMProviderError as exc:
            fallback_reason = str(exc)

    try:
        text = _call_chat_completion(
            openrouter_spec,
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
        return LLMResult(
            content=text,
            provider="openrouter",
            model=openrouter_spec.model,
            fallback_used=True,
            fallback_reason=fallback_reason,
        )
    except LLMProviderError as exc:
        openrouter_err = str(exc)
        # If OpenRouter returned empty/throttled content and Groq failed only with a short TPM cooldown,
        # wait once and retry Groq so consecutive searches do not fail unnecessarily.
        retry_match = re.search(
            r"Please try again in\s+(\d+(?:\.\d+)?)s",
            fallback_reason or "",
            flags=re.I,
        )
        if not force_fallback and retry_match:
            wait_seconds = min(float(retry_match.group(1)) + 0.5, 16.0)
            if wait_seconds > 0:
                time.sleep(wait_seconds)
                try:
                    text = _call_chat_completion(
                        groq_spec,
                        messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=timeout,
                    )
                    return LLMResult(
                        content=text,
                        provider="groq",
                        model=groq_spec.model,
                        fallback_used=False,
                    )
                except LLMProviderError as retry_exc:
                    fallback_reason = str(retry_exc)

        raise RuntimeError(
            f"All LLM providers failed. Groq error: [{fallback_reason}] | OpenRouter error: [{openrouter_err}]"
        ) from exc
