from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Ranking:
    scores: dict[str, float] = field(default_factory=dict)
    none_score: float = 0.0
    confidence: float = 0.0


@dataclass(frozen=True)
class Decision:
    collection: str | None
    score: float


@dataclass(frozen=True)
class RowDecision:
    action: str
    source: str
    row_id: int | None = None
    entry: int | None = None
    label: str = ""


@dataclass(frozen=True)
class PipelineResult:
    saved: bool
    collection: str | None = None
    created_collection: bool = False
    score: float | None = None
    row_id: int | None = None
    row_action: str | None = None
    row_source: str | None = None
    replaced: str | None = None
