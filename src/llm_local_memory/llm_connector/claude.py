from __future__ import annotations

import logging
from typing import Any

from .base import LLMConnector
from .models import Message, ToolRunner

log = logging.getLogger(__name__)


def _text(reply: Any) -> str:
    return "".join(block.text for block in reply.content if block.type == "text")


def _block_to_dict(block: Any) -> dict:
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": dict(block.input)}
    if block.type == "text":
        return {"type": "text", "text": block.text}
    return block.model_dump(exclude_none=True)


NUDGE = "Reply now with the JSON object described in your instructions."


def _conversation(messages: list[Message]) -> list[dict]:
    return [{"role": m.role, "content": m.content} for m in messages if m.content.strip()]


def _assistant_blocks(reply: Any) -> list[dict]:
    return [
        block
        for block in (_block_to_dict(b) for b in reply.content)
        if not (block["type"] == "text" and not block["text"].strip())
    ]


class ClaudeConnector(LLMConnector):
    def __init__(
        self,
        *,
        model: str = "claude-sonnet-5-5",
        api_key: str | None = None,
        max_tokens: int = 2048,
        max_tool_rounds: int = 5,
        client: Any = None,
        instructions: str | None = None,
    ) -> None:
        super().__init__(instructions=instructions)
        self._model = model
        self._max_tokens = max_tokens
        self._max_tool_rounds = max_tool_rounds
        if client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise ImportError(
                    "ClaudeConnector needs the anthropic package: "
                    "pip install 'llm-local-memory[claude]'"
                ) from exc
            client = anthropic.Anthropic(api_key=api_key)
        self._client = client

    @property
    def model(self) -> str:
        return self._model

    def _create(self, system: str, conversation: list[dict], **extra: Any) -> Any:
        options = {"system": system} if system else {}
        return self._client.messages.create(
            model=self._model, max_tokens=self._max_tokens, messages=conversation, **options, **extra
        )

    def _answer_after_empty_reply(self, system: str, conversation: list[dict], **extra: Any) -> str:
        log.warning("Model returned an empty reply; asking once more")
        text = _text(self._create(system, [*conversation, {"role": "user", "content": NUDGE}], **extra))
        return text or "Sorry, I could not produce an answer. Please try again."

    def _complete(self, system: str, messages: list[Message]) -> str:
        conversation = _conversation(messages)
        return _text(self._create(system, conversation)) or self._answer_after_empty_reply(system, conversation)

    def _complete_with_tools(self, system: str, messages: list[Message], tools: ToolRunner) -> str:
        conversation = _conversation(messages)
        specs = tools.specs()
        for _ in range(self._max_tool_rounds):
            reply = self._create(system, conversation, tools=specs)
            if reply.stop_reason != "tool_use":
                return _text(reply) or self._answer_after_empty_reply(
                    system, conversation, tools=specs, tool_choice={"type": "none"}
                )
            conversation.append({"role": "assistant", "content": _assistant_blocks(reply)})
            results = [
                {"type": "tool_result", "tool_use_id": block.id, "content": tools.run(block.name, dict(block.input))}
                for block in reply.content
                if block.type == "tool_use"
            ]
            conversation.append({"role": "user", "content": results})
        log.warning("Model still wanted tools after %d rounds; asking for the final answer", self._max_tool_rounds)
        final = self._create(system, conversation, tools=specs, tool_choice={"type": "none"})
        return _text(final) or self._answer_after_empty_reply(
            system, conversation, tools=specs, tool_choice={"type": "none"}
        )
