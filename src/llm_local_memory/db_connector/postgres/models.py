from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Collection:
    name: str
    description: str


@dataclass(frozen=True)
class Item:
    index: int
    text: str
    date: str | None = None


@dataclass(frozen=True)
class Row:
    id: int
    label: str
    session_id: str
    entries: int
    items: tuple[Item, ...] = ()

    @property
    def last_text(self) -> str:
        return self.items[-1].text if self.items else ""


@dataclass(frozen=True)
class WriteResult:
    collection: str
    row_id: int
    created: bool
    entries: int
    replaced: str | None = None


@dataclass(frozen=True)
class DeleteResult:
    collection: str
    row_id: int
    label: str


@dataclass(frozen=True)
class AppendResult:
    session_id: str
    created: bool
    entries: int
