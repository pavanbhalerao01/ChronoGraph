"""Live mode wiring (CHRONO_MODE=live): Neo4j store, Graphiti extraction, real-LLM engine port.

Start-up never crashes the API: if Neo4j or the LLM is unavailable the reason is reported by
/api/health and text ingestion answers 503 with that reason, while structured-claim endpoints
keep working (in memory).
"""
from __future__ import annotations

import asyncio
import logging
import threading
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException, Request

from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.trace import Tracer
from app.engine.types import Cardinality
from app.models.api import EpisodeIn, OpResult
from app.services.workspace import Workspace, new_id

log = logging.getLogger("chronograph.live")


def provider_problem(s: Any) -> str | None:
    """Missing configuration for the chosen LLM provider, or None."""
    need = {"openai": ("openai_api_key", "OPENAI_API_KEY"), "gemini": ("google_api_key", "GOOGLE_API_KEY"),
            "anthropic": ("anthropic_api_key", "ANTHROPIC_API_KEY")}.get(s.llm_provider)
    if need and not getattr(s, need[0]):
        return f"LLM_PROVIDER={s.llm_provider} needs {need[1]} in .env"
    if s.llm_provider == "anthropic" and not (s.openai_api_key or s.google_api_key):
        return "LLM_PROVIDER=anthropic needs OPENAI_API_KEY or GOOGLE_API_KEY for embeddings"
    if s.llm_provider == "ollama" and not s.llm_model:
        return "LLM_PROVIDER=ollama needs LLM_MODEL (e.g. llama3.1:8b)"
    return None


class LiveService:
    def __init__(self, settings: Any, workspace: Workspace) -> None:
        self.s = settings
        self.w = workspace
        self.driver: Any = None
        self.store: Any = None
        self.llm: Any = None
        self.adapter: Any = None
        self.problem: str | None = None
        self.schema_warnings: list[str] = []
        self.llm_calls_graphiti = 0
        self._loop = asyncio.new_event_loop()  # Graphiti's async driver lives on this loop only
        threading.Thread(target=self._loop.run_forever, name="graphiti", daemon=True).start()

    # ------------------------------------------------------------------ start-up
    def start(self) -> None:
        try:
            from neo4j import GraphDatabase

            from app.graph.neo4j_store import Neo4jStore
        except ImportError:
            self.problem = "live dependencies missing: run `uv sync --extra live`"
            return
        try:
            self.driver = GraphDatabase.driver(self.s.neo4j_uri, auth=(self.s.neo4j_user, self.s.neo4j_password))
            self.driver.verify_connectivity()
        except Exception as exc:  # noqa: BLE001
            self.problem = f"Neo4j not reachable at {self.s.neo4j_uri}: {exc}"
            if self.driver is not None:
                self.driver.close()
            self.driver = None
            return
        self.store = Neo4jStore(self.driver)
        self.schema_warnings = self.store.apply_schema()
        prob = provider_problem(self.s)
        if prob:
            self.problem = prob
        else:
            try:
                from app.graph.graphiti_adapter import CallCounter, GraphitiAdapter, make_llm_client
                from app.graph.llm_live import LiveLLM

                self.adapter = self._call(self._make_adapter(GraphitiAdapter))
                counter = CallCounter()
                self.llm = LiveLLM(counter.wrap(make_llm_client(self.s)), counter,
                                   timeout_s=float(getattr(self.s, "llm_timeout_s", 180)))
            except Exception as exc:  # noqa: BLE001
                self.problem = f"could not start Graphiti / LLM client: {exc}"
        self.w.engine_factory = self.make_engine
        self.w.reset()  # a fresh session: ChronoGraph facts in Neo4j are cleared (Graphiti's graph is kept)

    async def _make_adapter(self, cls: Any) -> Any:
        a = cls(self.s)
        await a.setup()
        return a

    def _call(self, coro: Any, timeout: float = 600) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def make_engine(self, cfg: EngineConfig, tracer: Tracer) -> ChronoEngine:
        self.store.clear()
        eng = ChronoEngine(cfg, store=self.store, llm=self.llm, tracer=tracer)
        for rel, card, origin in self.store.rules():
            if origin != "seed":
                eng.registry.set(rel, Cardinality(card), origin)  # type: ignore[arg-type]
        return eng

    def persist_rules(self) -> None:
        for e in self.w.engine.registry.all():
            self.store.put_rule(e.relation, str(e.cardinality), e.origin)

    # ------------------------------------------------------------------ status
    def neo4j_status(self) -> str:
        if self.driver is None:
            return f"unavailable: {self.problem}"
        try:
            self.driver.verify_connectivity()
            return "connected" if not self.problem else f"connected (text ingest disabled: {self.problem})"
        except Exception as exc:  # noqa: BLE001
            return f"error: {exc}"

    def llm_name(self) -> str:
        return self.llm.name if self.llm else "offline (fallback)"

    # ------------------------------------------------------------------ text ingest
    async def ingest_text(self, request: Request, body: EpisodeIn) -> OpResult:
        from app.api.deps import stream_ingest_events

        if self.adapter is None:
            raise HTTPException(503, f"live text ingest unavailable: {self.problem}")
        if not body.text or not body.text.strip():
            raise HTTPException(422, "text is empty")
        src = body.source_id or "news_live"
        ref = date.fromisoformat(body.reference_time[:10]) if body.reference_time else date.today()
        ref_dt = datetime(ref.year, ref.month, ref.day, 12, tzinfo=UTC)
        episode_id = new_id("ep")
        ext = await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(
            self.adapter.extract(body.text, source_id=src, reference_time=ref_dt, episode_id=episode_id), self._loop))
        self.llm_calls_graphiti += ext.llm_calls
        facts = [f.__dict__ for f in ext.facts]
        pre = [("INGEST", f"Graphiti extracted {len(ext.facts)} fact(s) from {src} ({ext.llm_calls} LLM calls)",
                {"episode_uuid": ext.episode_uuid, "facts": facts, "llm_calls": ext.llm_calls,
                 "note": "Graphiti's own invalid_at/expired_at are shown for comparison only; ChronoGraph decides."})]
        batch_id = new_id("b")
        before = self.w.engine.llm_calls
        events = await asyncio.to_thread(self.w.ingest, ext.claims, batch_id, True, pre)
        await asyncio.to_thread(self.persist_rules)
        self.w.episodes += 1
        if self.w.kind in ("empty", "live"):
            self.w.kind = "live"
            self.w.suggested = await asyncio.to_thread(self.w.suggest_from_graph)
        stream_ingest_events(request, events, batch_id, op="episode")
        return OpResult(batch_id=batch_id, counts=self.w.info(), detail={
            "episode_id": episode_id, "claims": len(ext.claims), "graphiti_facts": facts,
            "llm_calls": {"graphiti_extraction": ext.llm_calls, "chronograph": self.w.engine.llm_calls - before}})

    def close(self) -> None:
        if self.adapter is not None:
            try:
                self._call(self.adapter.close(), timeout=10)
            except Exception:  # noqa: BLE001
                pass
        if self.llm is not None:
            self.llm.close()
        if self.driver is not None:
            self.driver.close()
        self._loop.call_soon_threadsafe(self._loop.stop)
