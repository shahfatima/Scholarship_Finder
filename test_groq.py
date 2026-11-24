"""Quick connectivity test that loads GROQ_API_KEY from .env and sends 'hello'."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from config import get_groq_api_key

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-oss-20b"


def send_hello() -> str:
    """Send 'hello' to Groq Chat Completions and return the assistant reply."""
    api_key = get_groq_api_key()

    payload = {
        "model": DEFAULT_MODEL,
        "messages": [{"role": "user", "content": "hello"}],
        "max_tokens": 256,
    }
    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        GROQ_API_URL,
        data=data,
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
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Groq API HTTP {exc.code}: {error_body}") from exc

    return body["choices"][0]["message"]["content"].strip()


if __name__ == "__main__":
    reply = send_hello()
    print(f"Groq test succeeded! Model: {DEFAULT_MODEL}")
    print(f"Reply: {reply}")
