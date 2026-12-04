"""LLM port: the only way the engine reaches a language model.

The engine calls four operations; :class:`OfflineLLM` implements them with deterministic rules so
every decision is reproducible and testable without network access. The live implementation
(graph/llm_live.py) falls back to these same rules when a model's output cannot be parsed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from app.engine.types import Cardinality, ChangeType, Claim, Edge

if TYPE_CHECKING:
    from app.engine.query import Evidence, QueryPlan


@dataclass
class ChangeVerdict:
    type: ChangeType
    rationale: str
    confidence: float = 1.0
    decided_by: str = "llm"


class LLMPort(Protocol):
    name: str

    def classify_cardinality(self, relation: str, has_period: bool, examples: list[str]) -> Cardinality: ...

    def classify_change(self, claim: Claim, new: Edge, live: list[Edge], source_reliability: float,
                        gap: int, min_trust: float) -> ChangeVerdict: ...

    def plan(self, question: str, t_q: int) -> QueryPlan: ...

    def write(self, question: str, evidence: Evidence) -> str: ...


def offline_change_rule(new: Edge, live: list[Edge], source_reliability: float, gap: int,
                        min_trust: float) -> ChangeVerdict:
    """Prototype rule: a clearly later start from a trusted source is an update, else a dispute.

    ``gap`` is in time-key units; the prototype uses 5000 on yyyymmdd keys, which in practice
    means "starts in a later calendar year" than the latest live value.
    """
    latest = max(live, key=lambda e: e.valid_from)
    later = new.valid_from > latest.valid_from + gap
    trusted = source_reliability >= min_trust
    if later and trusted:
        return ChangeVerdict(ChangeType.UPDATE,
                             f"starts well after current value ({latest.o}) and source trust "
                             f"{source_reliability:.2f} ≥ {min_trust}", 1.0, "llm")
    why = "does not start clearly later" if not later else f"source trust {source_reliability:.2f} < {min_trust}"
    return ChangeVerdict(ChangeType.DISPUTE, f"ambiguous: {why}", 1.0, "llm")


class OfflineLLM:
    """Deterministic stand-in for an LLM (SPEC §4, §5, §7.3)."""

    name = "offline"

    def classify_cardinality(self, relation: str, has_period: bool, examples: list[str]) -> Cardinality:
        if relation.endswith("_MEMBER") or relation.endswith("_PRODUCT") or relation.startswith("HAS_"):
            return Cardinality.MULTI
        if has_period:
            return Cardinality.SERIES
        return Cardinality.FUNCTIONAL

    def classify_change(self, claim: Claim, new: Edge, live: list[Edge], source_reliability: float,
                        gap: int, min_trust: float) -> ChangeVerdict:
        return offline_change_rule(new, live, source_reliability, gap, min_trust)

    def plan(self, question: str, t_q: int) -> QueryPlan:
        from app.engine.planner import offline_plan

        return offline_plan(question, t_q)

    def write(self, question: str, evidence: Evidence) -> str:
        from app.engine.planner import offline_write

        return offline_write(question, evidence)
