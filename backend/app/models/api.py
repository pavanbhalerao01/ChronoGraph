"""Pydantic API schemas (SPEC §14). Dates are ISO-8601 strings at the API boundary."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Flags(BaseModel):
    f1: bool = True
    f2: bool = True
    f3: bool = True
    f4: bool = True

    def key(self) -> tuple[bool, bool, bool, bool]:
        return (self.f1, self.f2, self.f3, self.f4)


class ResetIn(BaseModel):
    mode: Literal["offline", "live"] | None = None  # None keeps the server's mode


class SyntheticIn(BaseModel):
    seed: int = 7
    n_companies: int = Field(60, ge=1, le=2000)
    false_rate: float = Field(0.15, ge=0, le=0.5)
    cue_drop: float = Field(0.15, ge=0, le=1)
    news_accuracy: float = Field(0.93, ge=0, le=1)
    late_rate: float = Field(0.10, ge=0, le=1)


class SourceIn(BaseModel):
    id: str = Field(..., pattern=r"^[A-Za-z0-9_.-]+$")
    type: Literal["official", "news", "forum", "other"] = "other"
    prior: float | None = Field(None, ge=0, le=1)
    name: str | None = None


class SourcePatch(BaseModel):
    prior: float = Field(..., ge=0, le=1)


class SourceOut(BaseModel):
    id: str
    type: str
    name: str | None
    prior: float
    agree: int
    disagree: int
    reliability: float
    history: list[float]


class ClaimIn(BaseModel):
    s: str
    p: str
    o: str
    valid_from: str
    period: int | None = None
    cue: Literal["update", "correction", "refine", "none"] = "none"
    source: str | None = None
    doc_date: str | None = None
    confidence: float = Field(1.0, ge=0, le=1)


class EpisodeIn(BaseModel):
    source_id: str | None = None
    claims: list[ClaimIn] | None = None  # offline
    text: str | None = None  # live
    reference_time: str | None = None  # live


class AttackIn(BaseModel):
    source_id: str = "forum_1"
    subject: str = "Acme"
    relation: str = "CEO_OF"
    object: str = "Vikram Das"
    valid_from: str = "2026-10-15"


class BatchIn(BaseModel):
    questions: list[str] = Field(..., min_length=1, max_length=50)
    t_q: str | None = None
    flags: Flags = Field(default_factory=Flags)
    delay_ms: int | None = Field(None, ge=0, le=5000)


class CompareIn(BaseModel):
    questions: list[str] = Field(..., min_length=1, max_length=100)
    t_q: str | None = None
    flags: Flags = Field(default_factory=Flags)


class ExplainIn(BaseModel):
    question: str
    t_q: str | None = None


class RegistryPut(BaseModel):
    cardinality: Literal["functional", "multi", "series", "immutable"]


class EvalRunIn(BaseModel):
    experiments: list[str] | None = None
    seeds: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])


class OpResult(BaseModel):
    ok: bool = True
    batch_id: str | None = None
    counts: dict[str, Any] = Field(default_factory=dict)
    detail: dict[str, Any] = Field(default_factory=dict)
