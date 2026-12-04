"""Live pipeline check WITHOUT Docker/Neo4j.

Real Graphiti extraction with your LLM key -> ChronoGraph adapter -> in-memory engine (LiveLLM for F3,
planner and writer) -> answers compared with newest-wins, on the four live-demo paragraphs:

    cd backend; uv run python -m app.live_check

It calls graphiti-core's ``extract_nodes`` / ``extract_edges`` directly (they only use the LLM);
Graphiti's Neo4j-backed dedup and invalidation steps are skipped. Everything printed comes from
the real model run.
"""
from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from app.config import Settings
from app.engine.baselines import NewestWins, baseline_answer
from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.timeutil import to_key
from app.engine.trace import ListSink, Tracer
from app.engine.types import Source
from app.graph.graphiti_adapter import (
    EXTRACTION_INSTRUCTIONS,
    CallCounter,
    edges_to_claims,
    make_embedder,
    make_llm_client,
    make_reranker,
)
from app.graph.llm_live import LiveLLM
from app.live_demo import EPISODES, QUESTIONS, SOURCES

T_Q = "2026-11-01"


async def main() -> None:
    from graphiti_core.graphiti_types import GraphitiClients
    from graphiti_core.nodes import EpisodeType, EpisodicNode
    from graphiti_core.utils.maintenance.edge_operations import extract_edges
    from graphiti_core.utils.maintenance.node_operations import extract_nodes

    s = Settings()
    cc = CallCounter()
    llm = cc.wrap(make_llm_client(s))
    clients = GraphitiClients.model_construct(driver=None, llm_client=llm, embedder=make_embedder(s),
                                              cross_encoder=make_reranker(s, llm), tracer=None)
    sink = ListSink()
    live = LiveLLM(make_llm_client(s), None, timeout_s=s.llm_timeout_s)
    eng = ChronoEngine(EngineConfig(), llm=live, tracer=Tracer(sink))
    nw = NewestWins()
    for x in SOURCES:
        eng.store.put_source(Source(x["id"], x["type"], x["prior"], name=x["name"]))
    print(f"provider={s.llm_provider} model={s.llm_model or '(graphiti default)'}")

    prev: list = []
    for i, (src, ref, text) in enumerate(EPISODES, 1):
        t, before = time.time(), cc.calls
        ref_dt = datetime.fromisoformat(ref).replace(hour=12, tzinfo=UTC)
        ep = EpisodicNode(name=f"ep{i}", group_id="check", source=EpisodeType.text, source_description=src,
                          content=text, valid_at=ref_dt, created_at=datetime.now(UTC))
        nodes, _ = await extract_nodes(clients, ep, prev, custom_extraction_instructions=EXTRACTION_INSTRUCTIONS)
        edges, _ = await extract_edges(clients, ep, nodes, prev, {("Entity", "Entity"): []}, group_id="check",
                                       custom_extraction_instructions=EXTRACTION_INSTRUCTIONS)
        prev.append(ep)
        ext = edges_to_claims(nodes, edges, source_id=src, reference_time=ref_dt, episode_text=text,
                              episode_id=f"ep{i}")
        print(f"\n[{i}] {src} {ref}: {len(nodes)} nodes, {len(edges)} edges, "
              f"{cc.calls - before} Graphiti LLM calls, {time.time() - t:.1f}s")
        for f in ext.facts:
            print(f"   graphiti {f.name}: {f.fact!r} valid_at={f.valid_at}")
            c = f.claim
            print(f"     -> {c['s']} {c['p']} {c['o']} from {c['valid_from']} period={c['period']} cue={c['cue']} "
                  f"conf={c['confidence']}" if c else f"     -> skipped: {f.skipped}")
        n0 = len(sink.events)
        for c in ext.claims:
            await asyncio.to_thread(eng.ingest, c)
            nw.ingest(c)
        for e in sink.events[n0:]:
            if e.stage in ("F1", "F3", "F2"):
                print(f"   {e.stage}: {e.title} [{e.decided_by}]")

    print(f"\nAnswers (t_q = {T_Q}):")
    for q in QUESTIONS:
        try:
            plan = await asyncio.to_thread(live.plan, q, to_key(T_Q))
            ev = eng.execute(plan)
            text = await asyncio.to_thread(live.write, q, ev)
            print(f"  Q {q}\n    ChronoGraph: {ev.values} | {text}\n    NewestWins: {baseline_answer(nw, plan).values}")
        except Exception as exc:  # noqa: BLE001
            print(f"  Q {q}: {type(exc).__name__}: {exc}")
    print(f"\nLLM calls: graphiti extraction {cc.calls}, ChronoGraph {eng.llm_calls}, fallbacks {live.fallbacks}")
    live.close()


if __name__ == "__main__":
    asyncio.run(main())
