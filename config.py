"""Configuration loader that reads environment variables and API keys from .env."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"

DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
DEFAULT_GROQ_MODELS: tuple[str, ...] = (
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "llama-3.1-8b-instant",
)
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"
DEFAULT_OPENROUTER_MODELS: tuple[str, ...] = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
    "google/gemma-4-31b-it:free",
)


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


def _dedupe_models(models: list[str]) -> list[str]:
    """Preserve order while removing blanks and duplicates."""
    seen: set[str] = set()
    ordered: list[str] = []
    for item in models:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return ordered


def get_groq_model() -> str:
    """Return configured primary Groq model or the verified default."""
    return get_env_value("GROQ_MODEL", DEFAULT_GROQ_MODEL) or DEFAULT_GROQ_MODEL


def get_groq_models() -> list[str]:
    """Return the ordered Groq fallback chain starting with primary model."""
    env_list = get_env_value("GROQ_MODELS")
    if env_list:
        return _dedupe_models(env_list.split(",") + list(DEFAULT_GROQ_MODELS))
    return _dedupe_models([get_groq_model(), *DEFAULT_GROQ_MODELS])


def get_openrouter_model() -> str:
    """Return configured primary OpenRouter free model or the verified default."""
    val = get_env_value("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL)
    if not val or val == "openrouter/free":
        return DEFAULT_OPENROUTER_MODEL
    return val


def get_openrouter_models() -> list[str]:
    """Return the ordered OpenRouter :free fallback chain."""
    env_list = get_env_value("OPENROUTER_MODELS")
    if env_list:
        return _dedupe_models(env_list.split(",") + list(DEFAULT_OPENROUTER_MODELS))
    return _dedupe_models([get_openrouter_model(), *DEFAULT_OPENROUTER_MODELS])
