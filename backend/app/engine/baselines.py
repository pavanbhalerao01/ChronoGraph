"""Baselines (SPEC §11), ported exactly from the prototype.

* NewestWins — Graphiti-style: any different object for the same key contradicts and the newest
  claim closes the old edge at its own valid_from.
* LatestDocument — vector-RAG style: answer with the value from the most recently published
  document that matches the question.
"""
from __future__ import annotations

from collections import defaultdict

from app.engine.query import Evidence, HopResult, QueryPlan
from app.engine.timeutil import TimeKey
from app.engine.types import Claim, Edge, EdgeState


class NewestWins:
    name = "NewestWins"
    label = "Newest-wins (Graphiti-style)"

    def __init__(self) -> None:
        self.E: dict[tuple, list[Edge]] = defaultdict(list)
        self.llm_calls = 0
        self._n = 0

    def ingest(self, c: Claim) -> None:
        key = (c.s, c.p) if c.period is None else (c.s, c.p, c.period)
        lst = self.E[key]
        if lst:
            self.llm_calls += 1  # contradiction check per new edge
        for e in lst:
            if e.o == c.o and e.valid_from == c.valid_from:
                e.sources[c.source] = 1.0
                return
        self._n += 1
        new = Edge(f"nw_{self._n}", c.s, c.p, c.o, c.valid_from, c.period, sources={c.source: 1.0},
                   created=self._n)
        for e in lst:
            if e.invalid_at is None and e.valid_from <= c.valid_from:
                e.invalid_at = c.valid_from
                e.state = EdgeState.SUPERSEDED
        later = [e.valid_from for e in lst if e.valid_from > c.valid_from]
        if later:
            new.invalid_at = min(later)  # bi-temporal late arrival
        lst.append(new)

    def at(self, s: str, p: str, t: TimeKey, period: int | None = None) -> list[str]:
        key = (s, p) if period is None else (s, p, period)
        c = [e for e in self.E[key] if e.valid_from <= t and (e.invalid_at is None or e.invalid_at > t)]
        if period is not None and not c:
            c = [e for e in self.E[key] if e.invalid_at is None or e.invalid_at > e.valid_from]
        return [max(c, key=lambda e: e.valid_from).o] if c else []

    def board(self, s: str, t: TimeKey) -> set[str]:
        return set(self.at(s, "BOARD_MEMBER", t))

    def multihop_prev_employer(self, co: str, t: TimeKey) -> list[str]:
        ceo = self.at(co, "CEO_OF", t)
        return self.at(ceo[0], "EMPLOYED_BY", t) if ceo else []  # one global filter

    def edges_for(self, s: str, p: str) -> list[Edge]:
        return [e for k, lst in self.E.items() if k[0] == s and k[1] == p for e in lst]


class LatestDocument:
    name = "LatestDocument"
    label = "Latest-doc (vector-RAG style)"

    def __init__(self) -> None:
        self.docs: dict[tuple, list[Claim]] = defaultdict(list)
        self.llm_calls = 0

    def ingest(self, c: Claim) -> None:
        self.docs[(c.s, c.p)].append(c)

    def at(self, s: str, p: str, t: TimeKey, period: int | None = None) -> list[str]:
        c = [x for x in self.docs[(s, p)] if x.valid_from <= t and (period is None or x.period == period)]
        return [max(c, key=lambda x: x.doc_date).o] if c else []

    def board(self, s: str, t: TimeKey) -> set[str]:
        c = sorted([x for x in self.docs[(s, "BOARD_MEMBER")] if x.valid_from <= t], key=lambda x: -x.doc_date)
        return {x.o for x in c[:3]}  # top-k retrieved chunks

    def multihop_prev_employer(self, co: str, t: TimeKey) -> list[str]:
        ceo = self.at(co, "CEO_OF", t)
        return self.at(ceo[0], "EMPLOYED_BY", t) if ceo else []


def baseline_answer(sys_: NewestWins | LatestDocument, plan: QueryPlan) -> Evidence:
    """Answer a general plan with one global time (baselines have no per-hop binding)."""
    ev = Evidence(plan)
    if plan.qtype == "board":
        ev.values = sorted(sys_.board(plan.anchor_entity, plan.t_q))
    else:
        entity: str | None = plan.anchor_entity
        for j, hop in enumerate(plan.hops):
            vals = sys_.at(entity, hop.relation, plan.t_q, hop.period) if entity else []
            ev.hops.append(HopResult(j, entity or "", hop.relation, plan.t_q, "query"))
            entity = vals[0] if vals else None
        ev.values = [entity] if entity else []
    ev.no_information = not ev.values
    return ev
