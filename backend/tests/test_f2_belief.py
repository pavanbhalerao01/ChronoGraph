from __future__ import annotations

import pytest

from app.engine.belief import rebalance, reliability, state_for, support, support_formula
from app.engine.types import Edge, EdgeState, Source
from tests.conftest import engine, mk


def _edge(id, o, vf, sources):
    return Edge(id, "Acme", "CEO_OF", o, vf, None, sources=dict(sources))


def test_reliability_formula():
    src = Source("news_0", "news", 0.7)
    assert reliability(src, 10) == pytest.approx(0.7)
    src.agree, src.disagree = 3, 1
    assert reliability(src, 10) == pytest.approx((7 + 3) / (10 + 3 + 1))
    assert reliability(src, 10, fixed=0.6) == 0.6


def test_support_and_formula_string():
    r = {"official_0": 0.9, "news_0": 0.7}.get
    e = _edge("e1", "A", 20200101, {"official_0": 1.0, "news_0": 0.5})
    assert support(e, r) == pytest.approx(0.9 + 0.35)
    assert support_formula(e, r) == "0.900 + 0.350 = 1.250"


def test_state_thresholds():
    assert state_for(0.8, True, 0.7, 0.3) == EdgeState.SUPPORTED
    assert state_for(0.8, False, 0.7, 0.3) == EdgeState.CONTESTED
    assert state_for(0.5, True, 0.7, 0.3) == EdgeState.CONTESTED
    assert state_for(0.2, False, 0.7, 0.3) == EdgeState.REJECTED


def test_rebalance_single_open_edge_is_supported():
    e = _edge("e1", "A", 20200101, {"forum_0": 1.0})
    e.state, e.belief = EdgeState.REJECTED, 0.1
    rebalance([e], lambda s: 0.5, True, 0.7, 0.3, lambda s, a: None)
    assert e.state == EdgeState.SUPPORTED and e.belief == 1.0


def test_rebalance_contested_does_not_touch_trust():
    votes = []
    a = _edge("e1", "A", 20200101, {"news_0": 1.0})
    b = _edge("e2", "B", 20210101, {"news_1": 1.0})
    res = rebalance([a, b], lambda s: 0.7, True, 0.7, 0.3, lambda s, ok: votes.append((s, ok)))
    assert a.belief == pytest.approx(0.5) and a.state == b.state == EdgeState.CONTESTED
    assert not res.settled and votes == []


def test_rebalance_settled_updates_trust():
    votes = []
    a = _edge("e1", "A", 20200101, {"official_0": 1.0, "official_1": 1.0, "news_0": 1.0})
    b = _edge("e2", "B", 20210101, {"forum_0": 1.0})
    r = {"official_0": 0.9, "official_1": 0.9, "news_0": 0.7, "forum_0": 0.4}.get
    res = rebalance([a, b], r, True, 0.7, 0.3, lambda s, ok: votes.append((s, ok)))
    assert res.settled and res.best is a
    assert a.belief == pytest.approx(2.5 / 2.9) and b.state == EdgeState.REJECTED
    assert sorted(votes) == sorted([("official_0", True), ("official_1", True), ("news_0", True),
                                    ("forum_0", False)])


def test_rebalance_f2_off_newest_wins():
    a = _edge("e1", "A", 20200101, {"official_0": 1.0, "official_1": 1.0})
    b = _edge("e2", "B", 20210101, {"forum_0": 1.0})
    rebalance([a, b], lambda s: 0.9, False, 0.7, 0.3, lambda s, ok: None)
    assert b.state == EdgeState.SUPPORTED and a.state == EdgeState.REJECTED


def test_closed_edges_are_not_rivals_in_rebalance():
    a = _edge("e1", "A", 20200101, {"news_0": 1.0})
    a.invalid_at = 20210101
    b = _edge("e2", "B", 20210101, {"forum_0": 1.0})
    rebalance([a, b], lambda s: 0.5, True, 0.7, 0.3, lambda s, ok: None)
    assert b.belief == 1.0 and b.state == EdgeState.SUPPORTED


def test_corroboration_adds_source_and_raises_support():
    eng, sink = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "official_0", cue="update"))
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "news_0", cue="update"))
    edges = eng.store.get_edges(("Acme", "CEO_OF"))
    assert len(edges) == 1 and set(edges[0].sources) == {"official_0", "news_0"}
    assert "CORROBORATE" in sink.stages()


def test_uniform_trust_ignores_learning():
    eng, _ = engine(fixed_reliability=0.6)
    eng.ensure_source("forum_0").disagree = 50
    assert eng.r("forum_0") == 0.6


def test_dispute_between_equal_sources_stays_contested_and_answer_reports_branch():
    eng, _ = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "news_0"))
    eng.ingest(mk("Acme", "CEO_OF", "Vikram", "2023-01-10", "news_1"))
    st = {e.o: e.state for e in eng.store.get_edges(("Acme", "CEO_OF"))}
    assert st == {"Rahul": EdgeState.CONTESTED, "Vikram": EdgeState.CONTESTED}
