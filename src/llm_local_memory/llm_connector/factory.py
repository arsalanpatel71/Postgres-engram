from __future__ import annotations

from ..config import Settings, get_settings
from .base import LLMConnector
from .claude import ClaudeConnector
from .ollama import OllamaConnector


# The one LLM every part of the library should use, chosen by USE_MODEL in .env
def get_connector(*, settings: Settings | None = None) -> LLMConnector:
    settings = settings or get_settings()
    if settings.use_model == "local":
        return OllamaConnector(model=settings.ollama_model, base_url=settings.ollama_base_url)
    if settings.use_model == "bifrost":
        try:
            from bifrost_client import get_client, load_config
        except ImportError as exc:
            raise ImportError(
                "USE_MODEL=bifrost needs the bifrost-client package: pip install -e ./bifrost/client"
            ) from exc
        config = load_config()
        return ClaudeConnector(client=get_client(config), model=config.model)
    return ClaudeConnector(model=settings.claude_model)
