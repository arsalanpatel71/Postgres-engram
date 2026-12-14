from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import find_dotenv, load_dotenv

DEFAULT_JEV_MODEL = "jev-latest"
DEFAULT_JEV_MATCH_THRESHOLD = 0.35
DEFAULT_USE_MODEL = "claude"
USE_MODEL_CHOICES = ("claude", "bifrost", "local")
DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "gemma4:12b"


# Everything the library reads from .env
@dataclass(frozen=True)
class Settings:
    database_url: str | None
    typesafe_api_key: str | None
    jev_model: str
    jev_match_threshold: float
    use_model: str
    claude_model: str
    ollama_base_url: str
    ollama_model: str


def _get(name: str) -> str | None:
    return (os.getenv(name) or "").strip() or None


def _get_float(name: str, default: float) -> float:
    value = _get(name)
    try:
        return float(value) if value is not None else default
    except ValueError:
        raise RuntimeError(f"{name} must be a number, got {value!r}.") from None


def _get_use_model() -> str:
    value = (_get("USE_MODEL") or DEFAULT_USE_MODEL).lower()
    if value not in USE_MODEL_CHOICES:
        raise RuntimeError(f"USE_MODEL must be one of {', '.join(USE_MODEL_CHOICES)}, got {value!r}.")
    return value


def load_settings(env_file: str | None = None) -> Settings:
    load_dotenv(env_file or find_dotenv(usecwd=True))
    return Settings(
        database_url=_get("DATABASE_URL"),
        typesafe_api_key=_get("TYPESAFE_API_KEY"),
        jev_model=_get("JEV_MODEL") or DEFAULT_JEV_MODEL,
        jev_match_threshold=_get_float("JEV_MATCH_THRESHOLD", DEFAULT_JEV_MATCH_THRESHOLD),
        use_model=_get_use_model(),
        claude_model=_get("CLAUDE_MODEL") or DEFAULT_CLAUDE_MODEL,
        ollama_base_url=_get("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL,
        ollama_model=_get("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL,
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
