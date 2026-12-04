from __future__ import annotations

import pytest

from app.engine.planner import UnsupportedQuestion, offline_plan, offline_write
from app.engine.query import Hop, QueryPlan, answerable, hop_time
from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.timeutil import to_key
from app.engine.types import Edge, EdgeState
from app.synth.generator import build_world
from app.synth.questions import answer, make_questions, plan_for
from tests.conftest import engine, mk

NOW = to_key("2026-11-01")


def _e(id, o, vf, inv=None, state=EdgeState.SUPPORTED, belief=1.0, created=0):
    return Edge(id, "Acme", "CEO_OF", o, vf, None, invalid_at=inv, state=state, belief=belief, created=created)


def test_answerable_never_returns_retracted_or_rejected():
    es = [_e("1", "A", 20200101, state=EdgeState.RETRACTED), _e("2", "B", 20200101, state=EdgeState.REJECTED),
          _e("3", "C", 20200101, state=EdgeState.SUPERSEDED, inv=20220101)]
    assert answerable(es, 20210101) == [es[2]]
    assert answerable(es, 20230101) == []


def test_refined_dropped_when_specific_value_exists():
    es = [_e("1", "Pune", 20160101, state=EdgeState.REFINED), _e("2", "Tech Park, Pune", 20160101)]
    assert answerable(es, 20250101) == [es[1]]
    assert answerable(es[:1], 20250101) == es[:1]


def test_hop_time_functions():
    e = _e("1", "A", 20230110, inv=20250301)
    assert hop_time("query", 20261101, 0, e) == 20261101
    assert hop_time("same", 20261101, 20240101, e) == 20240101
    assert hop_time("at_start", 20261101, 0, e) == 20230110
    assert hop_time("before_start", 20261101, 0, e) == 20230109
    assert hop_time("before_end", 20261101, 0, e) == 20250300
    assert hop_time("before_end", 20261101, 0, _e("2", "B", 20230110)) == 20261101


def test_no_information():
    eng, _ = engine()
    ev = eng.execute(QueryPlan("Nobody", NOW, [Hop("CEO_OF")], qtype="current"))
    assert ev.no_information and ev.values == []
    assert offline_write("q", ev).startswith("No information")


def test_contested_branch_is_returned():
    eng, _ = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "news_0"))
    eng.ingest(mk("Acme", "CEO_OF", "Vikram", "2023-01-10", "news_1"))
    eng.ingest(mk("Rahul", "EMPLOYED_BY", "Zenith", "2018-01-01", "news_0"))
    eng.ingest(mk("Vikram", "EMPLOYED_BY", "Globex", "2018-01-01", "news_0"))
    plan = QueryPlan("Acme", NOW, [Hop("CEO_OF"), Hop("EMPLOYED_BY", time_fn="before_start")], qtype="multihop")
    ev = eng.execute(plan)
    assert len(ev.hops[0].contested) == 2
    assert ev.values and ev.branches and set(ev.values + ev.branches[0]) == {"Zenith", "Globex"}
    assert "Contested values" in offline_write("q", ev)


def test_in_direction_hop():
    eng, _ = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "official_0", cue="update"))
    ev = eng.execute(QueryPlan("Rahul", NOW, [Hop("CEO_OF", direction="in")]))
    assert ev.values == ["Acme"]


@pytest.mark.parametrize("q,qtype,rel", [
    ("Who is Acme's CEO now?", "current", "CEO_OF"),
    ("Who is the CEO of Acme?", "current", "CEO_OF"),
    ("Who was Acme's CEO on 2020-05-01?", "asof", "CEO_OF"),
    ("Who was Acme's CEO in 2021?", "asof", "CEO_OF"),
    ("What was Acme's 2024 revenue?", "revenue", "REVENUE"),
    ("Where did Acme's 2025 CEO work before joining?", "multihop", "CEO_OF"),
    ("Who sits on Acme's board?", "board", "BOARD_MEMBER"),
    ("Where is Acme headquartered?", "hq", "HQ_IN"),
    ("What is C03's HQ?", "hq", "HQ_IN"),
])
def test_offline_planner_templates(q, qtype, rel):
    plan = offline_plan(q, NOW)
    assert plan.qtype == qtype and plan.hops[0].relation == rel
    assert plan.anchor_entity in ("Acme", "C03")


def test_planner_times():
    assert offline_plan("Who was Acme's CEO on 2020-05-01?", NOW).t_q == 20200501
    assert offline_plan("Where did Acme's 2025 CEO work before joining?", NOW).t_q == 20250701
    assert offline_plan("What was Acme's 2024 revenue?", NOW).hops[0].period == 2024


def test_unsupported_question():
    with pytest.raises(UnsupportedQuestion, match="unsupported question in offline mode"):
        offline_plan("What is the meaning of life?", NOW)


def test_general_executor_agrees_with_prototype_methods_on_synthetic_world():
    """execute(plan_for(q)) must give the same answer as the prototype-style methods."""
    claims, gold = build_world(seed=7)
    eng = ChronoEngine(EngineConfig(seeded_registry=False))
    for c in claims:
        eng.ingest(c)
    for q in make_questions(gold):
        a = answer(eng, q)
        ev = eng.execute(plan_for(q))
        if q.type == "board":
            assert set(ev.values) == set(a)
        else:
            assert ev.values == list(a), q


def test_f4_off_executor_uses_query_time_everywhere():
    eng, sink = engine(f4=False)
    eng.ingest(mk("Rahul", "EMPLOYED_BY", "Zenith", "2018-01-01", "news_0"))
    eng.ingest(mk("Rahul", "EMPLOYED_BY", "Acme", "2023-01-10", "official_0", cue="update"))
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "official_0", cue="update"))
    ev = eng.execute(offline_plan("Where did Acme's 2025 CEO work before joining?", NOW))
    assert ev.values == ["Acme"]
    assert {e.detail["time_fn"] for e in sink.events if e.stage == "F4"} == {"query"}
