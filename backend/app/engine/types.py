"""Domain model (SPEC §3). Plain dataclasses: the engine never touches I/O."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

from app.engine.timeutil import TimeKey


class Cardinality(StrEnum):
    FUNCTIONAL = "functional"
    MULTI = "multi"
    SERIES = "series"
    IMMUTABLE = "immutable"


class ChangeType(StrEnum):
    UPDATE = "update"
    CORRECTION = "correction"
    REFINE = "refine"
    DISPUTE = "dispute"


class Cue(StrEnum):
    UPDATE = "update"
    CORRECTION = "correction"
    REFINE = "refine"
    NONE = "none"


class EdgeState(StrEnum):
    SUPPORTED = "SUPPORTED"
    CONTESTED = "CONTESTED"
    SUPERSEDED = "SUPERSEDED"
    RETRACTED = "RETRACTED"
    REFINED = "REFINED"
    REJECTED = "REJECTED"


LIVE_STATES = (EdgeState.SUPPORTED, EdgeState.CONTESTED)
BALANCE_STATES = (EdgeState.SUPPORTED, EdgeState.CONTESTED, EdgeState.REJECTED)
ANSWERABLE_STATES = (EdgeState.SUPPORTED, EdgeState.CONTESTED, EdgeState.SUPERSEDED, EdgeState.REFINED)

SourceType = Literal["official", "news", "forum", "other"]


@dataclass
class Source:
    id: str
    type: SourceType
    prior: float
    agree: int = 0  # settled-dispute counters (F2)
    disagree: int = 0
    name: str | None = None


@dataclass
class Claim:
    """One extracted assertion. ``truth``/``kind`` are set only by the synthetic generator."""

    s: str
    p: str
    o: str
    valid_from: TimeKey
    period: int | None
    cue: Cue | str
    source: str
    doc_date: TimeKey
    confidence: float = 1.0
    episode_id: str | None = None
    truth: bool | None = None
    kind: str | None = None


@dataclass
class Edge:
    id: str
    s: str
    p: str
    o: str
    valid_from: TimeKey
    period: int | None
    invalid_at: TimeKey | None = None
    state: EdgeState = EdgeState.SUPPORTED
    sources: dict[str, float] = field(default_factory=dict)  # source id -> confidence
    belief: float = 1.0
    created: int = 0  # transaction-time counter (monotonic)
    expired_at: datetime | None = None
    change_type: ChangeType | None = None
    corrected_by: str | None = None
    refined_by: str | None = None
    episode_ids: list[str] = field(default_factory=list)

    def valid_at(self, t: TimeKey) -> bool:
        return self.valid_from <= t and (self.invalid_at is None or self.invalid_at > t)


EdgeKey = tuple  # (s, p) or (s, p, period)
