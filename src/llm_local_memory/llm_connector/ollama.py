from __future__ import annotations

import logging
from typing import Any

from .base import LLMConnector
from .models import Message, ToolRunner

log = logging.getLogger(__name__)

NUDGE = "Reply now with the JSON object described in your instructions."


class OllamaError(RuntimeError):
    pass


def _conversation(system: str, messages: list[Message]) -> list[dict]:
    chat = [{"role": m.role, "content": m.content} for m in messages if m.content.strip()]
    return [{"role": "system", "content": system}, *chat] if system else chat


def _to_ollama_tools(specs: list[dict]) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": spec["name"],
                "description": spec.get("description", ""),
                "parameters": spec.get("input_schema") or {"type": "object", "properties": {}},
            },
        }
        for spec in specs
    ]


# Talks to a model served by a local Ollama (POST /api/chat)
class OllamaConnector(LLMConnector):
    def __init__(
        self,
        *,
        model: str = "gemma4:12b",
        base_url: str = "http://localhost:11434",
        max_tokens: int = 2048,
        max_tool_rounds: int = 5,
        json_mode: bool = False,
        think: bool | None = False,
        timeout: float = 300.0,
        client: Any = None,
        instructions: str | None = None,
    ) -> None:
        super().__init__(instructions=instructions)
        self._model = model
        self._max_tokens = max_tokens
        self._max_tool_rounds = max_tool_rounds
        self._json_mode = json_mode
        self._think = think
        if client is None:
            try:
                import httpx
            except ImportError as exc:
                raise ImportError(
                    "OllamaConnector needs the httpx package: pip install 'llm-local-memory[ollama]'"
                ) from exc
            client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout)
        self._client = client

    @property
    def model(self) -> str:
        return self._model

    def _chat(self, conversation: list[dict], *, tools: list[dict] | None = None, json_mode: bool = False) -> dict:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": conversation,
            "stream": False,
            "options": {"num_predict": self._max_tokens},
        }
        if self._think is not None:
            body["think"] = self._think
        if tools:
            body["tools"] = tools
        elif json_mode:
            body["format"] = "json"
        try:
            response = self._client.post("/api/chat", json=body)
        except Exception as exc:
            raise OllamaError(
                f"Could not reach Ollama ({exc}). Is it running? Start it with `ollama serve`."
            ) from exc
        if response.status_code != 200:
            raise OllamaError(f"Ollama returned HTTP {response.status_code}: {response.text[:300]}")
        try:
            return response.json()["message"]
        except (KeyError, TypeError, ValueError) as exc:
            raise OllamaError(f"Unexpected Ollama response: {response.text[:300]}") from exc

    def _ask_again(self, conversation: list[dict], *, json_mode: bool) -> str:
        log.warning("Model returned an empty reply; asking once more")
        message = self._chat([*conversation, {"role": "user", "content": NUDGE}], json_mode=json_mode)
        return (message.get("content") or "").strip() or "Sorry, I could not produce an answer. Please try again."

    def _complete(self, system: str, messages: list[Message]) -> str:
        conversation = _conversation(system, messages)
        text = (self._chat(conversation, json_mode=self._json_mode).get("content") or "").strip()
        return text or self._ask_again(conversation, json_mode=self._json_mode)

    def _complete_with_tools(self, system: str, messages: list[Message], tools: ToolRunner) -> str:
        conversation = _conversation(system, messages)
        specs = _to_ollama_tools(tools.specs())
        for _ in range(self._max_tool_rounds):
            message = self._chat(conversation, tools=specs)
            calls = message.get("tool_calls") or []
            if not calls:
                text = (message.get("content") or "").strip()
                return text or self._ask_again(conversation, json_mode=self._json_mode)
            conversation.append(
                {"role": "assistant", "content": message.get("content") or "", "tool_calls": calls}
            )
            for call in calls:
                function = call.get("function") or {}
                name = function.get("name", "")
                arguments = function.get("arguments") or {}
                conversation.append(
                    {"role": "tool", "tool_name": name, "content": tools.run(name, dict(arguments))}
                )
        log.warning("Model still wanted tools after %d rounds; asking for the final answer", self._max_tool_rounds)
        conversation.append({"role": "user", "content": NUDGE})
        text = (self._chat(conversation, json_mode=self._json_mode).get("content") or "").strip()
        return text or self._ask_again(conversation, json_mode=self._json_mode)
