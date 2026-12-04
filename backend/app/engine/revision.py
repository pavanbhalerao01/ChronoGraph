"""Algorithm 1 — ``ingest(claim)``: the revision orchestrator.

Order of decisions (identical to the prototype's ``ChronoGraph.ingest``):
F1 cardinality gate -> corroboration -> insert edge -> F3 classify the clash -> apply its effect
(UPDATE / CORRECTION / REFINE) or settle a DISPUTE with F2. Every step emits a TraceEvent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.engine import belief as f2
from app.engine import changetype as f3
from app.engine.llm_port import LLMPort, OfflineLLM
from app.engine.query import QueryMixin
from app.engine.registry import RelationRegistry
from app.engine.store import InMemoryStore, Store
from app.engine.summaries import SummaryManager
from app.engine.timeutil import to_iso
from app.engine.trace import (
    CYPHER_READ_KEY,
    CYPHER_UPDATE_EDGES,
    CYPHER_UPDATE_TRUST,
    CYPHER_WRITE_EDGE,
    Tracer,
)
from app.engine.types import LIVE_STATES, Cardinality, ChangeType, Claim, Edge, EdgeState, Source

DEFAULT_PRIORS = {"official": 0.9, "news": 0.7, "forum": 0.4, "other": 0.5}


@dataclass
class EngineConfig:
    f1: bool = True
    f2: bool = True
    f3: bool = True
    f4: bool = True
    theta_hi: float = 0.7
    theta_lo: float = 0.3
    prior_k: float = 10.0
    priors: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_PRIORS))
    # Classifier fallback gap in time-key units (prototype: +5000 on yyyymmdd ints).
    fallback_gap: int = 5000
    fallback_min_trust: float = 0.6
    fixed_reliability: float | None = None  # UniformTrust baseline: r_s fixed, no learning effect
    self_correction_exemption: bool = True  # SPEC §6.4 — only switched off by a test
    seeded_registry: bool = True


def source_type_of(sid: str) -> str:
    for t in ("official", "news", "forum"):
        if sid.startswith(t):
            return t
    return "other"


class ChronoEngine(QueryMixin):
    name = "ChronoGraph"

    def __init__(self, cfg: EngineConfig | None = None, store: Store | None = None,
                 llm: LLMPort | None = None, tracer: Tracer | None = None) -> None:
        self.cfg = cfg or EngineConfig()
        self.store: Store = store or InMemoryStore()
        self.llm: LLMPort = llm or OfflineLLM()
        self.tracer = tracer or Tracer()
        self.registry = RelationRegistry(seeded=self.cfg.seeded_registry)
        self.summaries = SummaryManager()
        self.llm_calls = 0
        # transaction-time counter continues from what a persistent store already holds
        self.tx = int(getattr(self.store, "max_created", lambda: 0)())
        self.f3_events: list[str] = []
        # (generator kind, F3 type) — evaluation metadata only; rules never read claim.kind/truth
        self.f3_log: list[tuple[str | None, str]] = []
        self.dirty: set[str] = set()  # subjects that received a new edge (prototype F5 semantics)
        self.claims_ingested = 0

    # ------------------------------------------------------------------ sources / trust
    def ensure_source(self, sid: str) -> Source:
        src = self.store.get_source(sid)
        if src is None:
            typ = source_type_of(sid)
            src = Source(sid, typ, self.cfg.priors.get(typ, self.cfg.priors["other"]))  # type: ignore[arg-type]
            self.store.put_source(src)
        return src

    def r(self, sid: str) -> float:
        return f2.reliability(self.ensure_source(sid), self.cfg.prior_k, self.cfg.fixed_reliability)

    def _vote(self, sid: str, agreed: bool) -> None:
        src = self.ensure_source(sid)
        if agreed:
            src.agree += 1
        else:
            src.disagree += 1

    # ------------------------------------------------------------------ helpers
    def cardinality(self, c: Claim) -> Cardinality:
        if not self.cfg.f1:
            return Cardinality.FUNCTIONAL
        card = self.registry.peek(c.p)
        if card is None:
            card = self.registry.classify(c.p, self.llm, has_period=c.period is not None)
            self.llm_calls += 1
            self.tracer.emit("F1", f"New relation {c.p}: classified as {card}",
                             detail={"relation": c.p, "cardinality": str(card), "origin": "llm"},
                             decided_by="llm", llm_call=True) if self.tracer.enabled else None
        return card

    @staticmethod
    def key_of(c: Claim | Edge, card: Cardinality) -> tuple:
        return (c.s, c.p, c.period) if card == Cardinality.SERIES else (c.s, c.p)

    def _edge_brief(self, e: Edge) -> dict:
        return {"id": e.id, "o": e.o, "state": str(e.state), "belief": round(e.belief, 4),
                "valid_from": to_iso(e.valid_from), "invalid_at": to_iso(e.invalid_at),
                "sources": list(e.sources)}

    def _claim_dict(self, c: Claim) -> dict:
        return {"s": c.s, "p": c.p, "o": c.o, "valid_from": to_iso(c.valid_from), "period": c.period,
                "cue": str(c.cue), "source": c.source, "doc_date": to_iso(c.doc_date),
                "confidence": c.confidence, "episode_id": c.episode_id}

    def _states(self, edges: list[Edge]) -> dict[str, str]:
        return {e.id: str(e.state) for e in edges}

    def _trust_snapshot(self, sids) -> dict[str, float]:
        return {s: self.r(s) for s in sids}

    def _touch(self, edges: list[Edge], before: dict[str, str]) -> None:
        """Record state changes: expire time, store write-back, F5 dirty marks."""
        changed = [e for e in edges if before.get(e.id) != str(e.state)]
        now = datetime.now(UTC)
        for e in changed:
            if e.state not in LIVE_STATES:
                e.expired_at = now
        if changed:
            self.store.update_edges(changed)
            scopes = []
            for e in changed:
                scopes += self.summaries.mark(e)
            if self.tracer.enabled:
                self.tracer.emit("F5", f"{len(set(scopes))} summary scope(s) marked dirty",
                                 detail={"scopes": sorted(set(scopes)), "edges": [e.id for e in changed]},
                                 edge_ids=[e.id for e in changed], decided_by="rule:dirty_flag")

    # ------------------------------------------------------------------ Algorithm 1
    def ingest(self, c: Claim) -> None:
        self.claims_ingested += 1
        tr = self.tracer.enabled
        self.ensure_source(c.source)
        if tr:
            self.tracer.emit("INGEST", f"{c.source}: {c.s} {c.p} {c.o} (from {to_iso(c.valid_from)})",
                             claim=self._claim_dict(c), detail={"cue": str(c.cue)}, cypher=CYPHER_READ_KEY)
        kind = self.cardinality(c)
        key = self.key_of(c, kind)
        # One transaction per key (SPEC §10.2): read the key's edges, decide in Python, write them all back
        # (beliefs can change without a state change, so every edge of the key is written).
        with self.store.transaction():
            self._ingest_key(c, kind, key, tr)
            self.store.update_edges(self.store.get_edges(key))

    def _ingest_key(self, c: Claim, kind: Cardinality, key: tuple, tr: bool) -> None:
        lst = self.store.get_edges(key)
        if tr:
            self.tracer.emit("F1", f"{c.p} is {kind} → key {' / '.join(str(k) for k in key)}"
                             f" ({len(lst)} existing edge(s))",
                             detail={"relation": c.p, "cardinality": str(kind), "key": list(key),
                                     "f1": self.cfg.f1, "existing": [self._edge_brief(e) for e in lst]},
                             edge_ids=[e.id for e in lst], decided_by="registry")
        for e in lst:  # corroboration
            if e.o == c.o and (kind != Cardinality.FUNCTIONAL or e.valid_from == c.valid_from
                               or c.cue == "none"):
                e.sources[c.source] = c.confidence
                if c.episode_id:
                    e.episode_ids.append(c.episode_id)
                self.store.update_edges([e])
                if tr:
                    self.tracer.emit("CORROBORATE", f"{c.source} corroborates {e.o} ({e.id})",
                                     detail={"edge": self._edge_brief(e)}, edge_ids=[e.id],
                                     claim=self._claim_dict(c), decided_by="rule:same_object",
                                     cypher=CYPHER_UPDATE_EDGES)
                self._settle(key, lst, reason="corroboration")
                return
        self.tx += 1
        new = Edge(f"e_{self.tx}", c.s, c.p, c.o, c.valid_from, c.period, sources={c.source: c.confidence},
                   created=self.tx, episode_ids=[c.episode_id] if c.episode_id else [])
        self.store.put_edge(new, key)
        lst = self.store.get_edges(key)
        self.dirty.add(c.s)
        self.summaries.mark(new)
        if tr:
            self.tracer.emit("INGEST", f"New edge {new.id}: {c.s} {c.p} {c.o}",
                             detail={"edge": self._edge_brief(new)}, edge_ids=[new.id],
                             states_after={new.id: str(new.state)}, cypher=CYPHER_WRITE_EDGE)
        if kind == Cardinality.MULTI:
            if tr:
                self.tracer.emit("F1", f"{c.p} is multi-valued: {c.o} added, nothing closed",
                                 detail={"cardinality": "multi"}, edge_ids=[new.id], decided_by="registry")
            return
        live = [e for e in lst if e is not new and e.state in LIVE_STATES]
        if not live:
            return
        self._revise(c, new, live, lst, key, kind)

    def _revise(self, c: Claim, new: Edge, live: list[Edge], lst: list[Edge], key: tuple,
                kind: Cardinality) -> None:
        tr = self.tracer.enabled
        before = self._states(lst)
        cls = f3.classify(c, new, live, f3=self.cfg.f3, llm=self.llm, r=self.r,
                          gap=self.cfg.fallback_gap, min_trust=self.cfg.fallback_min_trust)
        if cls.llm_call:
            self.llm_calls += 1
        ctype = cls.type
        self.f3_events.append(str(ctype))
        self.f3_log.append((c.kind, str(ctype)))
        new.change_type = ctype
        trust_before: dict[str, float] = {}
        if ctype == ChangeType.REFINE:
            f3.apply_refine(c, new, live)
        elif ctype == ChangeType.UPDATE:
            f3.apply_update(new, live, lst)
        elif ctype == ChangeType.CORRECTION:
            penalised = {s for e in live for s in e.sources}
            trust_before = self._trust_snapshot(penalised) if tr else {}
            f3.apply_correction(c, new, live, kind, lambda s: self._vote(s, False),
                                self.cfg.self_correction_exemption)
        if tr:
            self.tracer.emit(
                "F3", f"{str(ctype).upper()}: {c.o} vs {', '.join(e.o for e in live)}",
                detail={"type": str(ctype), "rationale": cls.rationale, "f3": self.cfg.f3,
                        "live": [self._edge_brief(e) for e in live], "new": self._edge_brief(new)},
                edge_ids=[new.id] + [e.id for e in live], claim=self._claim_dict(c),
                states_before=before, states_after=self._states(lst),
                trust_changes={s: [round(v, 4), round(self.r(s), 4)] for s, v in trust_before.items()
                               if abs(v - self.r(s)) > 1e-12},
                decided_by=cls.decided_by, llm_call=cls.llm_call,
                cypher=CYPHER_UPDATE_EDGES if ctype != ChangeType.DISPUTE else None)
        if ctype == ChangeType.DISPUTE:
            self._settle(key, lst, reason="dispute", before=before)
        else:
            self._touch(lst, before)

    def _settle(self, key: tuple, lst: list[Edge], reason: str, before: dict[str, str] | None = None) -> None:
        tr = self.tracer.enabled
        before = before if before is not None else self._states(lst)
        sids = {s for e in lst for s in e.sources}
        trust_before = self._trust_snapshot(sids) if tr else {}
        res = f2.rebalance(lst, self.r, self.cfg.f2, self.cfg.theta_hi, self.cfg.theta_lo, self._vote,
                           explain=tr)
        if tr and len(res.open_edges) >= 2:
            trust = {s: [round(v, 4), round(self.r(s), 4)] for s, v in trust_before.items()
                     if abs(v - self.r(s)) > 1e-12}
            best = res.best
            self.tracer.emit(
                "F2", (f"Belief: {best.o} {best.belief:.2f}" if best else "Belief rebalanced")
                + (" — settled" if res.settled else " — contested" if res.mode == "belief" else ""),
                detail={"reason": reason, "mode": res.mode, "settled": res.settled,
                        "support": res.supports, "theta_hi": self.cfg.theta_hi, "theta_lo": self.cfg.theta_lo,
                        "edges": [self._edge_brief(e) for e in res.open_edges]},
                edge_ids=[e.id for e in res.open_edges], states_before=before, states_after=self._states(lst),
                beliefs={e.id: round(e.belief, 4) for e in res.open_edges}, trust_changes=trust,
                decided_by="rule:belief" if res.mode == "belief" else "rule:newest_wins",
                cypher=CYPHER_UPDATE_TRUST if trust else CYPHER_UPDATE_EDGES)
        self._touch(lst, before)

    # ------------------------------------------------------------------ F5 text
    def describe(self, entity: str, year: int | None, t_now: int) -> tuple[str, set[str]]:
        """Deterministic offline summary text from as-of facts (live mode swaps in an LLM)."""
        t = t_now if year is None else min(t_now, year * 10000 + 1231)
        parts, covers = [], set()
        rels = sorted({e.p for e in self.store.edges_for_subject(entity)})
        for p in rels:
            kind = self._card_for_query(p)
            if kind == Cardinality.SERIES:
                es = [e for e in self.store.edges_for_subject(entity) if e.p == p
                      and e.state in (EdgeState.SUPPORTED, EdgeState.CONTESTED)
                      and (year is None or e.period == year)]
                if es:
                    ordered = sorted(es, key=lambda x: x.period or 0)
                    parts.append(f"{p}: " + ", ".join(f"{e.period}={e.o}" for e in ordered))
                    covers |= {e.id for e in es}
                continue
            cands, _, _ = self.candidates(entity, p, t)
            if kind == Cardinality.MULTI:
                if cands:
                    parts.append(f"{p}: {', '.join(sorted(e.o for e in cands))}")
            elif cands:
                parts.append(f"{p}: {max(cands, key=lambda e: (round(e.belief, 6), e.valid_from, e.created)).o}")
            covers |= {e.id for e in cands}
        scope = f"{entity} in {year}" if year else f"{entity} as of {to_iso(t)}"
        return (f"{scope} — " + ("; ".join(parts) if parts else "no facts")), covers
