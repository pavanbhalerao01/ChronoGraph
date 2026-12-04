"""F1 — cardinality gate (SPEC §4).

The registry decides which facts can compete at all: a new board member must never close the
old ones, and revenue for 2023 must never conflict with revenue for 2024.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.engine.types import Cardinality, Edge

if TYPE_CHECKING:
    from app.engine.llm_port import LLMPort

Origin = Literal["seed", "llm", "manual"]

SEED: dict[str, Cardinality] = {
    "CEO_OF": Cardinality.FUNCTIONAL,
    "EMPLOYED_BY": Cardinality.FUNCTIONAL,
    "HQ_IN": Cardinality.FUNCTIONAL,
    "BOARD_MEMBER": Cardinality.MULTI,
    "PRODUCT": Cardinality.MULTI,
    "REVENUE": Cardinality.SERIES,
    "FOUNDED_ON": Cardinality.IMMUTABLE,
}

# Raw relation phrase (already lowercased, punctuation stripped) -> canonical relation.
SYNONYMS: dict[str, str] = {
    "chief executive of": "CEO_OF",
    "chief executive officer of": "CEO_OF",
    "ceo of": "CEO_OF",
    "ceo": "CEO_OF",
    "is ceo of": "CEO_OF",
    "headquartered in": "HQ_IN",
    "headquarters in": "HQ_IN",
    "hq in": "HQ_IN",
    "based in": "HQ_IN",
    "located in": "HQ_IN",
    "works for": "EMPLOYED_BY",
    "works at": "EMPLOYED_BY",
    "employed by": "EMPLOYED_BY",
    "worked at": "EMPLOYED_BY",
    "worked for": "EMPLOYED_BY",
    "board member of": "BOARD_MEMBER",
    "board member": "BOARD_MEMBER",
    "sits on board of": "BOARD_MEMBER",
    "on board of": "BOARD_MEMBER",
    "director of": "BOARD_MEMBER",
    "revenue": "REVENUE",
    "revenue of": "REVENUE",
    "has revenue": "REVENUE",
    "founded on": "FOUNDED_ON",
    "founded in": "FOUNDED_ON",
    "product": "PRODUCT",
    "makes": "PRODUCT",
    "has product": "PRODUCT",
}


# Phrases whose grammatical subject is the *person* while the canonical relation is keyed on the
# company: "Rahul is CEO of Acme" -> (Acme, CEO_OF, Rahul). Used for LLM-extracted triples.
INVERSE_PHRASES: dict[str, str] = {
    "ceo of": "CEO_OF", "is ceo of": "CEO_OF", "chief executive of": "CEO_OF", "chief executive officer of": "CEO_OF",
    "serves as ceo of": "CEO_OF", "appointed ceo of": "CEO_OF", "became ceo of": "CEO_OF", "named ceo of": "CEO_OF",
    "leads": "CEO_OF", "board member of": "BOARD_MEMBER", "sits on board of": "BOARD_MEMBER",
    "on board of": "BOARD_MEMBER", "director of": "BOARD_MEMBER", "joined board of": "BOARD_MEMBER",
    "member of board of": "BOARD_MEMBER",
}
EXTRA_SYNONYMS: dict[str, str] = {
    "has ceo": "CEO_OF", "is led by": "CEO_OF", "is headquartered in": "HQ_IN", "headquartered at": "HQ_IN",
    "moved headquarters to": "HQ_IN", "relocated to": "HQ_IN", "has board member": "BOARD_MEMBER",
    "has revenue": "REVENUE", "reported revenue": "REVENUE", "revenue was": "REVENUE", "has revenue of": "REVENUE",
    "previously worked at": "EMPLOYED_BY", "formerly worked at": "EMPLOYED_BY", "worked at before": "EMPLOYED_BY",
    "joined": "EMPLOYED_BY", "employee of": "EMPLOYED_BY",
}


def canonical(raw: str) -> tuple[str, bool]:
    """Canonical relation plus whether subject and object must be swapped."""
    s = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", raw.strip().lower().replace("_", " "))).strip()
    if s.upper().replace(" ", "_") in SEED:  # an exact canonical name is taken in canonical direction
        return s.upper().replace(" ", "_"), False
    if s in INVERSE_PHRASES:
        return INVERSE_PHRASES[s], True
    if s in EXTRA_SYNONYMS:
        return EXTRA_SYNONYMS[s], False
    return normalise(raw), False


def normalise(raw: str) -> str:
    """Lowercase, strip punctuation, map synonyms, then UPPER_SNAKE."""
    s = re.sub(r"[^\w\s]", " ", raw.strip().lower().replace("_", " "))
    s = re.sub(r"\s+", " ", s).strip()
    if s in SYNONYMS:
        return SYNONYMS[s]
    return re.sub(r"\s+", "_", s).upper()


@dataclass
class RegistryEntry:
    relation: str
    cardinality: Cardinality
    origin: Origin


class RelationRegistry:
    """relation -> (Cardinality, origin). Unknown relations are classified once by the LLMPort.

    ``seeded=False`` starts empty so that every relation is learned through the LLM port; the
    evaluation uses this "cold start" setting because the prototype charges one cached
    cardinality call per distinct relation (SPEC §11.2 compares LLM-call counts).
    """

    def __init__(self, seeded: bool = True) -> None:
        self.entries: dict[str, RegistryEntry] = {}
        if seeded:
            for rel, card in SEED.items():
                self.entries[rel] = RegistryEntry(rel, card, "seed")

    def __contains__(self, relation: str) -> bool:
        return relation in self.entries

    def peek(self, relation: str) -> Cardinality | None:
        e = self.entries.get(relation)
        return e.cardinality if e else None

    def classify(self, relation: str, llm: LLMPort, has_period: bool, examples: list[str] | None = None
                 ) -> Cardinality:
        """Ask the LLM once and cache (caller counts the call and emits the trace event)."""
        card = llm.classify_cardinality(relation, has_period=has_period, examples=examples or [])
        self.entries[relation] = RegistryEntry(relation, card, "llm")
        return card

    def set(self, relation: str, card: Cardinality, origin: Origin = "manual") -> RegistryEntry:
        e = RegistryEntry(relation, Cardinality(card), origin)
        self.entries[relation] = e
        return e

    def all(self) -> list[RegistryEntry]:
        return list(self.entries.values())


def intervals_overlap(a: Edge, b: Edge) -> bool:
    a_end = a.invalid_at if a.invalid_at is not None else float("inf")
    b_end = b.invalid_at if b.invalid_at is not None else float("inf")
    return a.valid_from < b_end and b.valid_from < a_end


def rivals(e1: Edge, e2: Edge, card: Cardinality, k1: tuple, k2: tuple) -> bool:
    """Same key, different object, not MULTI, and (IMMUTABLE or overlapping intervals)."""
    if k1 != k2 or e1.o == e2.o or card == Cardinality.MULTI:
        return False
    return card == Cardinality.IMMUTABLE or intervals_overlap(e1, e2)
