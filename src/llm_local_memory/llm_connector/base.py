from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Mapping, Sequence, Union

from ..utils.instructions import build_system_prompt, load_instructions
from ..utils.parser import parse_reply
from ..utils.models import MemoryReply
from .models import Message, ToolRunner

MessageLike = Union[Message, Mapping[str, str]]


def _normalize(messages: Sequence[MessageLike]) -> list[Message]:
    return [
        m if isinstance(m, Message) else Message(role=m["role"], content=m["content"])
        for m in messages
    ]


# Calls one LLM provider and returns its answer as a MemoryReply
class LLMConnector(ABC):
    def __init__(self, *, instructions: str | None = None) -> None:
        self._instructions = instructions if instructions is not None else load_instructions()

    @abstractmethod
    def _complete(self, system: str, messages: list[Message]) -> str:
        pass

    def _complete_with_tools(self, system: str, messages: list[Message], tools: ToolRunner) -> str:
        raise NotImplementedError(f"{type(self).__name__} does not support tools.")

    def complete_text(self, prompt: str, *, system: str | None = None) -> str:
        return self._complete(system or "", [Message(role="user", content=prompt)])

    def generate(
        self,
        messages: Sequence[MessageLike],
        *,
        system: str | None = None,
        memory_context: str | None = None,
        tools: ToolRunner | None = None,
    ) -> MemoryReply:
        full_system = build_system_prompt(
            self._instructions, user_system=system, memory_context=memory_context
        )
        history = _normalize(messages)
        raw = (
            self._complete(full_system, history)
            if tools is None
            else self._complete_with_tools(full_system, history, tools)
        )
        return parse_reply(raw)
