"""Verify that GROQ, SERPER, and OPENROUTER keys work with real minimal API calls.

Prints only PASS/FAIL status; never prints or logs API keys.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

from config import (
    get_groq_api_key,
    get_groq_model,
    get_openrouter_api_key,
    get_openrouter_model,
    get_serper_api_key,
)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
SERPER_API_URL = "https://google.serper.dev/search"


def check_groq() -> tuple[bool, str]:
    """Send a minimal chat completion to Groq without exposing credentials."""
    try:
        api_key = get_groq_api_key(required=True)
    except Exception:
        return False, "GROQ_API_KEY missing"

    model = get_groq_model()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK"}],
        "max_tokens": 128,
    }
    if "gpt-oss" in model:
        payload["reasoning_effort"] = "low"

    req = urllib.request.Request(
        GROQ_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ScholarshipFinderAI/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return (bool(content.strip()), "ok" if content.strip() else "empty response")
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, type(exc).__name__


def check_serper() -> tuple[bool, str]:
    """Send a minimal search query to Serper without exposing credentials."""
    try:
        api_key = get_serper_api_key(required=True)
    except Exception:
        return False, "SERPER_API_KEY missing"

    req = urllib.request.Request(
        SERPER_API_URL,
        data=json.dumps({"q": "scholarship", "num": 1}).encode("utf-8"),
        headers={
            "X-API-KEY": api_key,
            "Content-Type": "application/json",
            "User-Agent": "ScholarshipFinderAI/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        organic = body.get("organic") or []
        return (len(organic) > 0, "ok" if organic else "no results")
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, type(exc).__name__


def check_openrouter() -> tuple[bool, str]:
    """Send a minimal chat completion to OpenRouter without exposing credentials."""
    try:
        api_key = get_openrouter_api_key(required=True)
    except Exception:
        return False, "OPENROUTER_API_KEY missing"

    if api_key.lower().startswith("your_") or "placeholder" in api_key.lower():
        return False, "OPENROUTER_API_KEY placeholder"

    model = get_openrouter_model()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK"}],
        "max_tokens": 64,
    }
    req = urllib.request.Request(
        OPENROUTER_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ScholarshipFinderAI/1.0",
            "HTTP-Referer": "http://localhost:8000",
            "X-Title": "Scholarship Finder AI - Pakistan",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        choices = body.get("choices") or [{}]
        msg = (choices[0].get("message") or {}) if choices else {}
        content = (msg.get("content") or msg.get("reasoning") or "").strip()
        return (bool(content), "ok" if content else "empty response")
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, type(exc).__name__


def main() -> int:
    groq_ok, groq_detail = check_groq()
    serper_ok, serper_detail = check_serper()
    openrouter_ok, openrouter_detail = check_openrouter()

    print(f"GROQ: {'PASS' if groq_ok else f'FAIL ({groq_detail})'}")
    print(f"SERPER: {'PASS' if serper_ok else f'FAIL ({serper_detail})'}")
    print(f"OPENROUTER: {'PASS' if openrouter_ok else f'FAIL ({openrouter_detail})'}")

    return 0 if (groq_ok and serper_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
