"""Neo4jStore integration tests (SPEC §10.2). Skipped unless Neo4j is reachable with the .env settings.

Run with:  docker compose up -d neo4j   then   uv run python -m pytest -q -m neo4j
"""
from __future__ import annotations

import pytest

from app.config import get_settings
from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.types import Edge, EdgeState, Source
from app.synth.demo_acme import DEMO_QUESTIONS, DEMO_SOURCES, demo_claims

pytestmark = pytest.mark.neo4j


@pytest.fixture(scope="module")
def driver():
    neo4j = pytest.importorskip("neo4j", reason="live extra not installed (uv sync --extra live)")
    s = get_settings()
    try:
        d = neo4j.GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_user, s.neo4j_password),
                                       connection_timeout=3)
        d.verify_connectivity()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Neo4j not reachable at {s.neo4j_uri}: {exc}")
    yield d
    d.close()


@pytest.fixture
def store(driver):
    from app.graph.neo4j_store import Neo4jStore

    st = Neo4jStore(driver, group_id="chronograph_pytest")
    st.apply_schema()
    st.clear()
    yield st
    st.clear()


def test_transaction_identity_and_roundtrip(store):
    key = ("Acme", "CEO_OF")
    e = Edge("e_t1", "Acme", "CEO_OF", "Rahul Mehta", 20230110, None, sources={"official_0": 1.0})
    with store.transaction():
        store.put_edge(e, key)
        assert store.get_edges(key)[0] is e  # identity map inside the transaction
        e.belief = 0.8
    got = store.get_edges(key)
    assert len(got) == 1 and got[0].belief == 0.8 and got[0].sources == {"official_0": 1.0}
    assert store.max_created() == 0 and store.keys() == [key] and store.subjects() == ["Acme"]


def test_rollback_on_error(store):
    key = ("Acme", "HQ_IN")
    with pytest.raises(RuntimeError), store.transaction():
        store.put_edge(Edge("e_t2", "Acme", "HQ_IN", "Pune", 20200101, None), key)
        raise RuntimeError("boom")
    assert store.get_edges(key) == []


def test_sources_and_rules_persist(store):
    store.put_source(Source("forum_9", "forum", 0.4, name="Forum"))
    with store.transaction():
        src = store.get_source("forum_9")
        src.disagree += 1
        assert store.get_source("forum_9") is src
    assert store.get_source("forum_9").disagree == 1
    store.put_rule("ADVISOR", "multi", "llm")
    assert ("ADVISOR", "multi", "llm") in store.rules()


def test_engine_on_neo4j_matches_in_memory(store):
    """The demo story through Neo4j gives exactly the same edges, states, beliefs and answers."""
    mem = ChronoEngine(EngineConfig())
    neo = ChronoEngine(EngineConfig(), store=store)
    for eng in (mem, neo):
        for s in DEMO_SOURCES:
            eng.store.put_source(Source(s.id, s.type, s.prior, name=s.name))
        for c in demo_claims():
            eng.ingest(c)

    def snap(eng):
        return sorted((e.s, e.p, e.o, e.valid_from, e.invalid_at, str(e.state), round(e.belief, 9), e.period)
                      for e in eng.store.all_edges())

    assert snap(neo) == snap(mem)
    assert {s.id: (s.agree, s.disagree) for s in neo.store.all_sources()} == \
        {s.id: (s.agree, s.disagree) for s in mem.store.all_sources()}
    t_now = 20261101
    for q in DEMO_QUESTIONS:
        a = mem.execute(mem.llm.plan(q, t_now))
        b = neo.execute(neo.llm.plan(q, t_now))
        assert a.values == b.values, q
    assert any(e.state == EdgeState.REJECTED for e in neo.store.all_edges())
