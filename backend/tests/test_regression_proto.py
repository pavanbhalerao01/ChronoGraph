"""SPEC §11.2 / §17.2 — the port must reproduce the prototype exactly.

Runs the reference prototype itself and the ported engine on the same seeds and asserts identical
per-type accuracies and LLM-call counts for every system and every ablation.
"""
from __future__ import annotations

import pytest

from app.engine.baselines import LatestDocument, NewestWins
from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.trace import ListSink, Tracer
from app.synth.generator import build_world
from app.synth.questions import make_questions, run

ABLATIONS = {"full": {}, "-F1": {"f1": False}, "-F2": {"f2": False}, "-F3": {"f3": False}, "-F4": {"f4": False}}


def _claim_tuple(c):
    return (c.s, c.p, c.o, c.valid_from, c.period, str(c.cue), c.source, c.doc_date, c.truth, c.kind)


def _systems(proto):
    yield "NewestWins", NewestWins, proto.NewestWins
    yield "LatestDocument", LatestDocument, proto.FlatLatest
    for name, kw in ABLATIONS.items():
        yield (f"ChronoGraph{name}", lambda kw=kw: ChronoEngine(EngineConfig(seeded_registry=False, **kw)),
               lambda kw=kw: proto.ChronoGraph(**kw))


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 7])
def test_identical_to_prototype(proto, seed):
    claims, gold = build_world(seed=seed)
    p_claims, p_gold = proto.build_world(seed=seed)
    assert [_claim_tuple(c) for c in claims] == [_claim_tuple(c) for c in p_claims]
    q, pq = make_questions(gold, seed), proto.make_questions(p_gold, seed)
    assert len(q) == len(pq)
    for name, mine, theirs in _systems(proto):
        acc, perf = run(mine(), claims, q)
        p_acc, p_perf = proto.run(theirs(), p_claims, pq)
        assert acc == p_acc, f"{name} seed {seed}: {acc} != {p_acc}"
        assert perf["llm_calls"] == p_perf["conflict_llm_calls"], name


def test_seed7_headline_numbers(proto):
    """SPEC §13.3: seed 7 ChronoGraph overall 0.953 (865 of 908 correct)."""
    claims, gold = build_world(seed=7)
    acc, perf = run(ChronoEngine(EngineConfig(seeded_registry=False)), claims, make_questions(gold))
    assert perf["n_correct"] == 865 and perf["n_questions"] == 908
    assert round(acc["overall"], 3) == 0.953


def test_tracing_does_not_change_results():
    claims, gold = build_world(seed=7)
    q = make_questions(gold)
    sink = ListSink()
    traced = ChronoEngine(EngineConfig(seeded_registry=False), tracer=Tracer(sink))
    acc_t, perf_t = run(traced, claims, q)
    acc, perf = run(ChronoEngine(EngineConfig(seeded_registry=False)), claims, q)
    assert acc == acc_t and perf["llm_calls"] == perf_t["llm_calls"]
    assert {"INGEST", "F1", "F2", "F3", "CORROBORATE", "F5"} <= set(sink.stages())
