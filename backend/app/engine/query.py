"""F4 — per-hop temporal assembly (SPEC §7).

Each hop of a multi-hop question is evaluated at its own time: "where did the 2025 CEO work
before joining?" must read EMPLOYED_BY just before that CEO's start date, not at query time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from app.engine.timeutil import T_INF, TimeKey, prev, to_iso
from app.engine.trace import CYPHER_AS_OF
from app.engine.types import ANSWERABLE_STATES, Cardinality, Edge, EdgeState

if TYPE_CHECKING:
    from app.engine.revision import ChronoEngine

TimeFn = Literal["query", "before_start", "at_start", "before_end", "same"]
MAX_BRANCHES = 3


@dataclass
class Hop:
    relation: str
    direction: Literal["out", "in"] = "out"
    time_fn: TimeFn = "query"
    period: int | None = None


@dataclass
class QueryPlan:
    anchor_entity: str
    t_q: TimeKey
    hops: list[Hop]
    qtype: str = "generic"  # current | asof | multihop | board | hq | revenue | generic


@dataclass
class HopResult:
    index: int
    entity: str
    relation: str
    t: TimeKey
    time_fn: str
    candidates: list[Edge] = field(default_factory=list)
    chosen: list[Edge] = field(default_factory=list)
    contested: list[Edge] = field(default_factory=list)
    cardinality: str = "functional"


@dataclass
class Evidence:
    plan: QueryPlan
    hops: list[HopResult] = field(default_factory=list)
    values: list[str] = field(default_factory=list)
    no_information: bool = False
    branches: list[list[str]] = field(default_factory=list)  # alternative answers via contested values

    @property
    def edges(self) -> list[Edge]:
        return [e for h in self.hops for e in h.chosen]


def answerable(edges: list[Edge], t: TimeKey) -> list[Edge]:
    """Prototype ``_valid``: answerable states valid at t; drop REFINED if anything more specific exists."""
    c = [e for e in edges if e.state in ANSWERABLE_STATES and e.valid_from <= t
         and (e.invalid_at is None or e.invalid_at > t)]
    refined = [e for e in c if e.state != EdgeState.REFINED]
    return refined or c


def rank(e: Edge) -> tuple:
    return (round(e.belief, 6), e.valid_from, e.created)


def hop_time(fn: str, t_q: TimeKey, t_prev: TimeKey, e_prev: Edge | None) -> TimeKey:
    if fn == "query" or e_prev is None:
        return t_q if fn != "same" else t_prev
    if fn == "same":
        return t_prev
    if fn == "at_start":
        return e_prev.valid_from
    if fn == "before_start":
        return prev(e_prev.valid_from)
    if fn == "before_end":
        return prev(e_prev.invalid_at) if e_prev.invalid_at is not None else t_q
    raise ValueError(f"unknown time function {fn}")


class QueryMixin:
    """Read side of :class:`ChronoEngine`. Methods ``at``/``board``/``multihop_prev_employer``
    mirror the prototype exactly (used by the evaluation); ``execute`` runs a general QueryPlan."""

    def _card_for_query(self: ChronoEngine, p: str) -> Cardinality:
        if not self.cfg.f1:
            return Cardinality.FUNCTIONAL
        return self.registry.peek(p) or Cardinality.FUNCTIONAL

    def _key_for(self: ChronoEngine, s: str, p: str, period: int | None, kind: Cardinality) -> tuple:
        return (s, p, period) if kind == Cardinality.SERIES else (s, p)

    def candidates(self: ChronoEngine, s: str, p: str, t: TimeKey, period: int | None = None
                   ) -> tuple[list[Edge], Cardinality, TimeKey]:
        kind = self._card_for_query(p)
        key = self._key_for(s, p, period, kind)
        t_eff = T_INF if kind == Cardinality.SERIES else t
        return answerable(self.store.get_edges(key), t_eff), kind, t_eff

    def at(self: ChronoEngine, s: str, p: str, t: TimeKey, period: int | None = None) -> list[str]:
        c, _, _ = self.candidates(s, p, t, period)
        return [max(c, key=rank).o] if c else []

    def board(self: ChronoEngine, s: str, t: TimeKey) -> set[str]:
        return {e.o for e in answerable(self.store.get_edges((s, "BOARD_MEMBER")), t)}

    def multihop_prev_employer(self: ChronoEngine, co: str, t: TimeKey) -> list[str]:
        c = answerable(self.store.get_edges((co, "CEO_OF")), t)
        if not c:
            return []
        e1 = max(c, key=rank)
        t2 = prev(e1.valid_from) if self.cfg.f4 else t
        return self.at(e1.o, "EMPLOYED_BY", t2)

    # ------------------------------------------------------------------ general plans
    def _hop(self: ChronoEngine, idx: int, entity: str, hop: Hop, t: TimeKey) -> HopResult:
        if hop.direction == "out":
            cands, kind, t_eff = self.candidates(entity, hop.relation, t, hop.period)
        else:
            kind = self._card_for_query(hop.relation)
            t_eff = T_INF if kind == Cardinality.SERIES else t
            cands = answerable(self.store.edges_for_object(entity, hop.relation), t_eff)
        r = HopResult(idx, entity, hop.relation, t_eff, hop.time_fn, candidates=cands, cardinality=str(kind))
        if not cands:
            return r
        if kind == Cardinality.MULTI:
            r.chosen = list(cands)
        else:
            r.chosen = [max(cands, key=rank)]
            contested = [e for e in cands if e.state == EdgeState.CONTESTED]
            if len(contested) >= 2:
                r.contested = sorted(contested, key=rank, reverse=True)[:MAX_BRANCHES]
        return r

    def execute(self: ChronoEngine, plan: QueryPlan) -> Evidence:
        """Run hops in order. Branch 0 follows the best value; contested alternatives open up to
        ``MAX_BRANCHES`` extra branches that are followed through the remaining hops."""
        ev = Evidence(plan)
        # (entity, edge that led here, time used at previous hop, branch id)
        frontier: list[tuple[str, Edge | None, TimeKey, int]] = [(plan.anchor_entity, None, plan.t_q, 0)]
        n_branches = 1
        for j, hop in enumerate(plan.hops):
            nxt: list[tuple[str, Edge | None, TimeKey, int]] = []
            for entity, e_prev, t_prev, br in frontier:
                fn = hop.time_fn if self.cfg.f4 else "query"
                t = hop_time(fn, plan.t_q, t_prev, e_prev)
                hr = self._hop(j, entity, hop, t)
                if br == 0:
                    ev.hops.append(hr)
                if self.tracer.enabled:
                    self.tracer.emit(
                        "F4", f"Hop {j + 1}: {entity} -{hop.relation}-> ? as of {to_iso(t)} ({fn})"
                        + (f" [branch {br}]" if br else ""),
                        detail={"hop": j + 1, "branch": br, "entity": entity, "relation": hop.relation,
                                "t": to_iso(t), "time_fn": fn, "f4": self.cfg.f4,
                                "cardinality": hr.cardinality,
                                "candidates": [self._edge_brief(e) for e in hr.candidates],
                                "chosen": [e.id for e in hr.chosen],
                                "contested": [self._edge_brief(e) for e in hr.contested]},
                        edge_ids=[e.id for e in hr.candidates],
                        beliefs={e.id: round(e.belief, 4) for e in hr.candidates},
                        decided_by="rule:as_of", cypher=CYPHER_AS_OF,
                    )
                for e in hr.chosen:
                    nxt.append((e.o if hop.direction == "out" else e.s, e, t, br))
                for e in hr.contested:
                    if e in hr.chosen or n_branches > MAX_BRANCHES:
                        continue
                    nxt.append((e.o if hop.direction == "out" else e.s, e, t, n_branches))
                    n_branches += 1
            frontier = nxt
        main = [ent for ent, _, _, br in frontier if br == 0]
        ev.no_information = not main
        ev.values = main
        alts: dict[int, list[str]] = {}
        for ent, _, _, br in frontier:
            if br:
                alts.setdefault(br, []).append(ent)
        ev.branches = list(alts.values())
        return ev
