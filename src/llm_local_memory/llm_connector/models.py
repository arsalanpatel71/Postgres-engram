from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Message:
    role: str
    content: str


# Tools the model may call during a reply
class ToolRunner(Protocol):
    def specs(self) -> list[dict]:
        pass

    def run(self, name: str, arguments: dict) -> str:
        pass
