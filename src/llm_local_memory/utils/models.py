from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MemoryReply:
    response: str
    is_saved_for_future: bool = False
    is_saved_text: str = ""
    raw: str = ""
    parsed: bool = True
