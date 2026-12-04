"""Workspace: the app-level state (one ChronoGraph engine + both baselines over the same claims).

Every ingest goes to all three systems so the UI can compare them side by side. The claim log
is kept so engines with ablation flags can be rebuilt on demand for the Compare tab.
"""
from __future__ import annotations

import itertools
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from app.engine.baselines import LatestDocument, NewestWins
from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.timeutil import TimeKey, to_iso, to_key
from app.engine.trace import ListSink, NullSink, Tracer
from app.engine.types import Claim, Source
from app.synth import demo_acme
from app.synth.generator import NOW as SYNTH_NOW
from app.synth.generator import build_world, synth_sources

_ids = itertools.count(1)


def new_id(prefix: str) -> str:
    return f"{prefix}_{next(_ids)}"


class Workspace:
    def __init__(self, theta_hi: float = 0.7, theta_lo: float = 0.3, prior_k: float = 10.0,
                 delay_ms: int = 150, mode: str = "offline") -> None:
        self.base_cfg = dict(theta_hi=theta_hi, theta_lo=theta_lo, prior_k=prior_k)
        self.delay_ms = delay_ms
        self.mode = mode
        self.answers: dict[str, list[dict[str, Any]]] = {}
        # Live mode swaps in an engine backed by Neo4j + a real LLM (services/live.py).
        self.engine_factory: Callable[[EngineConfig, Tracer], ChronoEngine] | None = None
        # live text ingest runs in a worker thread; the engine and the tracer are not re-entrant
        self.lock = threading.RLock()
        self.reset()

    # ------------------------------------------------------------------ lifecycle
    def reset(self, mode: str | None = None) -> None:
        if mode:
            self.mode = mode
        self.tracer = Tracer()
        cfg = EngineConfig(**self.base_cfg)
        make = self.engine_factory or (lambda c, t: ChronoEngine(c, tracer=t))
        self.engine = make(cfg, self.tracer)
        self.nw = NewestWins()
        self.ld = LatestDocument()
        self.claim_log: list[Claim] = []
        self.kind = "empty"
        self.gold: dict | None = None
        self.t_now: TimeKey = to_key(date.today())
        self.trust_history: dict[str, list[float]] = {}
        self.version = 0
        self._ablation: dict[tuple, tuple[int, ChronoEngine]] = {}
        self.episodes = 0
        self.suggested: list[str] = []

    def add_sources(self, sources: list[Source]) -> None:
        for s in sources:
            self.engine.store.put_source(Source(s.id, s.type, s.prior, name=s.name))
        self._record_trust()

    def load_demo(self, batch_id: str | None = None) -> list[dict]:
        self.reset()
        self.kind = "demo"
        self.add_sources(demo_acme.DEMO_SOURCES)
        self.suggested = list(demo_acme.DEMO_QUESTIONS)
        events = self.ingest(demo_acme.demo_claims(), batch_id=batch_id, trace=True)
        self.engine.summaries.ensure_scopes("Acme", [2023, 2024, 2025, 2026])
        self.refresh_summaries()
        return events

    def load_synthetic(self, seed: int = 7, **kw: Any) -> dict[str, int]:
        self.reset()
        self.kind = "synthetic"
        claims, gold = build_world(seed=seed, **kw)
        self.gold = gold
        self.t_now = SYNTH_NOW
        self.add_sources(synth_sources(kw.get("news_accuracy", 0.93)))
        self.ingest(claims, trace=False)
        cos = sorted(gold["ceo"])[:2]
        self.suggested = [q for co in cos for q in (f"Who is {co}'s CEO now?", f"Who sits on {co}'s board?",
                                                    f"Where did {co}'s 2022 CEO work before joining?",
                                                    f"What was {co}'s 2023 revenue?", f"Where is {co} headquartered?")]
        return {"claims": len(claims), "companies": len(gold["ceo"]), "edges": len(self.engine.store.all_edges())}

    # ------------------------------------------------------------------ tracing
    @contextmanager
    def capture(self, batch_id: str | None, question_id: str | None = None) -> Iterator[ListSink]:
        sink = ListSink()
        self.tracer.sink = sink
        self.tracer.context(batch_id, question_id)
        try:
            yield sink
        finally:
            self.tracer.sink = NullSink()
            self.tracer.context(None, None)

    # ------------------------------------------------------------------ ingest
    def ingest(self, claims: list[Claim], batch_id: str | None = None, trace: bool = True,
               preamble: list[tuple[str, str, dict[str, Any]]] | None = None) -> list[dict]:
        """``preamble`` = extra (stage, title, detail) events emitted first, e.g. Graphiti's extraction."""
        with self.lock:
            return self._ingest(claims, batch_id, trace, preamble)

    def _ingest(self, claims: list[Claim], batch_id: str | None, trace: bool,
                preamble: list[tuple[str, str, dict[str, Any]]] | None) -> list[dict]:
        events: list[dict] = []
        if trace:
            with self.capture(batch_id) as sink:
                for stage, title, detail in preamble or []:
                    self.tracer.emit(stage, title, detail=detail)
                for c in claims:
                    self._ingest_one(c)
            events = [e.to_dict() for e in sink.events]
        else:
            for c in claims:
                self._ingest_one(c)
        self.version += 1
        self._record_trust()
        return events

    def _ingest_one(self, c: Claim) -> None:
        self.engine.ingest(c)
        self.nw.ingest(c)
        self.ld.ingest(c)
        self.claim_log.append(c)

    def _record_trust(self) -> None:
        for src in self.engine.store.all_sources():
            h = self.trust_history.setdefault(src.id, [])
            r = round(self.engine.r(src.id), 4)
            if not h or h[-1] != r:
                h.append(r)

    def engine_for(self, flags: tuple[bool, bool, bool, bool]) -> ChronoEngine:
        """The live engine for all-on flags; otherwise a replica rebuilt from the claim log (cached)."""
        if all(flags):
            return self.engine
        hit = self._ablation.get(flags)
        if hit and hit[0] == self.version:
            return hit[1]
        f1, f2, f3, f4 = flags
        eng = ChronoEngine(EngineConfig(f1=f1, f2=f2, f3=f3, f4=f4, **self.base_cfg))
        for s in self.engine.store.all_sources():
            eng.store.put_source(Source(s.id, s.type, s.prior, name=s.name))
        for c in self.claim_log:
            eng.ingest(c)
        self._ablation[flags] = (self.version, eng)
        return eng

    # ------------------------------------------------------------------ sources
    def source_out(self, s: Source) -> dict[str, Any]:
        return {"id": s.id, "type": s.type, "name": s.name, "prior": s.prior, "agree": s.agree,
                "disagree": s.disagree, "reliability": self.engine.r(s.id),
                "history": self.trust_history.get(s.id, [])}

    def sources(self) -> list[dict[str, Any]]:
        return [self.source_out(s) for s in self.engine.store.all_sources()]

    # ------------------------------------------------------------------ summaries
    def refresh_summaries(self) -> int:
        out = self.engine.summaries.refresh(lambda ent, y: self.engine.describe(ent, y, self.t_now))
        return len(out)

    # ------------------------------------------------------------------ info
    def info(self) -> dict[str, Any]:
        return {"mode": self.mode, "kind": self.kind, "n_sources": len(self.engine.store.all_sources()),
                "n_claims": len(self.claim_log), "n_edges": len(self.engine.store.all_edges()),
                "n_entities": len(self.engine.store.subjects()) if hasattr(self.engine.store, "subjects") else None,
                "llm_calls": {"chronograph": self.engine.llm_calls, "newest_wins": self.nw.llm_calls},
                "t_now": to_iso(self.t_now), "suggested_questions": self.suggested,
                "episodes": self.episodes}

    def suggest_from_graph(self, limit: int = 8) -> list[str]:
        """Questions the offline templates understand, built from the facts actually stored.

        Used after free-text (live) episodes, where no scripted question list exists.
        """
        rels: dict[str, dict[str, list]] = {}
        for e in self.engine.store.all_edges():
            rels.setdefault(e.s, {}).setdefault(e.p, []).append(e)
        out: list[str] = []
        for s, by in rels.items():
            if "CEO_OF" in by:
                out.append(f"Who is {s}'s CEO now?")
                first = min(by["CEO_OF"], key=lambda e: e.valid_from)
                if any(x.p == "EMPLOYED_BY" for x in self.engine.store.edges_for_subject(first.o)):
                    out.append(f"Where did {s}'s {first.valid_from // 10000} CEO work before joining?")
            if "BOARD_MEMBER" in by:
                out.append(f"Who sits on {s}'s board?")
            for y in sorted({e.period for e in by.get("REVENUE", []) if e.period}):
                out.append(f"What was {s}'s {y} revenue?")
            if "HQ_IN" in by:
                out.append(f"Where is {s} headquartered?")
        return out[:limit]

    def resolve_entity(self, name: str) -> str:
        """Case-insensitive match against known entities; unknown names are returned unchanged."""
        low = name.strip().lower()
        for e in self.engine.store.all_edges():
            for cand in (e.s, e.o):
                if cand.lower() == low:
                    return cand
        return name.strip()
