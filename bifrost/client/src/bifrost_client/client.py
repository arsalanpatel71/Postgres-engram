from __future__ import annotations

import os
from dataclasses import dataclass

import anthropic
from dotenv import find_dotenv, load_dotenv

DEFAULT_MODEL = "claude-sonnet-5-5"


@dataclass(frozen=True)
class BifrostConfig:
    base_url: str
    api_key: str
    model: str


def load_config(env_file: str | None = None) -> BifrostConfig:
    if env_file:
        load_dotenv(env_file)
    else:
        load_dotenv(find_dotenv(usecwd=True))
        load_dotenv(find_dotenv())
    missing = [name for name in ("BIFROST_BASE_URL", "BIFROST_API_KEY") if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"Set {', '.join(missing)} in .env (see .env.example).")

    root = os.environ["BIFROST_BASE_URL"].strip().rstrip("/")
    if not root.endswith("/anthropic"):
        root += "/anthropic"
    return BifrostConfig(
        base_url=root,
        api_key=os.environ["BIFROST_API_KEY"].strip(),
        model=os.getenv("BIFROST_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
    )


# An Anthropic SDK client that sends every request through Bifrost
def get_client(config: BifrostConfig | None = None) -> anthropic.Anthropic:
    config = config or load_config()
    return anthropic.Anthropic(
        base_url=config.base_url,
        api_key=config.api_key,
        default_headers={"x-bf-vk": config.api_key},
    )
