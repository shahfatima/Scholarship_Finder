"""Configuration loader that reads environment variables and API keys from .env."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"

DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
DEFAULT_OPENROUTER_MODEL = "openrouter/free"


def load_env(env_path: Path = ENV_PATH) -> None:
    """Load key=value pairs from .env into os.environ without overwriting existing vars."""
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def get_env_value(key: str, default: str = "") -> str:
    """Load .env and return the trimmed value for an environment variable."""
    load_env()
    return os.environ.get(key, default).strip()


def get_groq_api_key(required: bool = True) -> str:
    """Return GROQ_API_KEY loaded from .env or environment."""
    api_key = get_env_value("GROQ_API_KEY")
    if required and not api_key:
        raise RuntimeError("GROQ_API_KEY is missing. Please set it in .env.")
    return api_key


def get_openrouter_api_key(required: bool = False) -> str:
    """Return OPENROUTER_API_KEY loaded from .env or environment."""
    api_key = get_env_value("OPENROUTER_API_KEY")
    if required and not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is missing. Please set it in .env.")
    return api_key


def get_serper_api_key(required: bool = False) -> str:
    """Return SERPER_API_KEY loaded from .env or environment."""
    api_key = get_env_value("SERPER_API_KEY")
    if required and not api_key:
        raise RuntimeError("SERPER_API_KEY is missing. Please set it in .env.")
    return api_key


def get_groq_model() -> str:
    """Return configured Groq model or the verified default."""
    return get_env_value("GROQ_MODEL", DEFAULT_GROQ_MODEL) or DEFAULT_GROQ_MODEL


def get_openrouter_model() -> str:
    """Return configured OpenRouter model or the default."""
    return get_env_value("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL) or DEFAULT_OPENROUTER_MODEL
