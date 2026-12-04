from __future__ import annotations

from app.engine.changetype import apply_correction, apply_refine, apply_update, classify
from app.engine.llm_port import OfflineLLM
from app.engine.types import Cardinality, ChangeType, Claim, Edge, EdgeState
from tests.conftest import engine, mk

LLM = OfflineLLM()


def _e(id, o, vf, sources=("official_0",), state=EdgeState.SUPPORTED):
    return Edge(id, "Acme", "CEO_OF", o, vf, None, state=state, sources={s: 1.0 for s in sources})


def _c(o, vf, source="news_0", cue="none"):
    return Claim("Acme", "CEO_OF", o, vf, None, cue, source, vf)


def _cls(c, live, trust=0.7, f3=True):
    new = Edge("n", c.s, c.p, c.o, c.valid_from, None, sources={c.source: 1.0})
    return classify(c, new, live, f3=f3, llm=LLM, r=lambda s: trust, gap=5000, min_trust=0.6)


def test_rule1_ablation_dispute():
    assert _cls(_c("B", 20230101, cue="update"), [_e("e1", "A", 20200101)], f3=False).type == ChangeType.DISPUTE


def test_rule2_cue_correction_and_refine():
    live = [_e("e1", "A", 20200101)]
    assert _cls(_c("B", 20200101, cue="correction"), live).type == ChangeType.CORRECTION
    assert _cls(_c("B", 20200101, cue="refine"), live).decided_by == "rule:cue"


def test_rule3_self_correction_same_source_same_date():
    cls = _cls(_c("B", 20200101, source="official_0", cue="update"), [_e("e1", "A", 20200101)])
    assert cls.type == ChangeType.CORRECTION and cls.decided_by == "rule:self_correction"


def test_rule4_update_cue():
    assert _cls(_c("B", 20230101, cue="update"), [_e("e1", "A", 20200101)]).type == ChangeType.UPDATE
    same = _cls(_c("B", 20200101, cue="update"), [_e("e1", "A", 20200101)])
    assert same.type == ChangeType.DISPUTE and same.decided_by == "rule:same_date"


def test_rule5_suffix_refine():
    live = [Edge("e1", "Acme", "HQ_IN", "Pune", 20160101, None, sources={"official_0": 1.0})]
    c = Claim("Acme", "HQ_IN", "Tech Park, Pune", 20160101, None, "none", "news_0", 20240201)
    assert _cls(c, live).type == ChangeType.REFINE


def test_rule6_llm_fallback():
    live = [_e("e1", "A", 20200101)]
    later_trusted = _cls(_c("B", 20220101), live, trust=0.7)
    assert later_trusted.type == ChangeType.UPDATE and later_trusted.llm_call
    assert _cls(_c("B", 20220101), live, trust=0.4).type == ChangeType.DISPUTE  # untrusted
    assert _cls(_c("B", 20200601), live, trust=0.9).type == ChangeType.DISPUTE  # not clearly later


def test_update_effect_closes_earlier_and_late_arrival():
    old = _e("e1", "A", 20200101)
    newer = _e("e2", "C", 20240101)
    new = _e("n", "B", 20220101)
    changed = apply_update(new, [old, newer], [old, newer, new])
    assert changed == [old] and old.invalid_at == 20220101 and old.state == EdgeState.SUPERSEDED
    assert new.invalid_at == 20240101 and newer.state == EdgeState.SUPPORTED


def test_correction_effect_retracts_and_exempts_issuer():
    penalised = []
    old = _e("e1", "14", 20240101, sources=("official_0", "news_0"))
    new = _e("n", "12", 20240101)
    c = _c("12", 20240101, source="official_0", cue="correction")
    apply_correction(c, new, [old], Cardinality.FUNCTIONAL, penalised.append)
    assert old.state == EdgeState.RETRACTED and old.corrected_by == "n"
    assert penalised == ["news_0"]


def test_correction_series_retracts_any_start_date():
    old = _e("e1", "14", 20240101)
    new = _e("n", "12", 20240301)
    apply_correction(_c("12", 20240301, cue="correction"), new, [old], Cardinality.SERIES, lambda s: None)
    assert old.state == EdgeState.RETRACTED


def test_refine_effect():
    old = Edge("e1", "Acme", "HQ_IN", "Pune", 20160101, None, invalid_at=20200101)
    c = Claim("Acme", "HQ_IN", "Tech Park, Pune", 20160101, None, "refine", "news_0", 20240201)
    new = Edge("n", "Acme", "HQ_IN", c.o, c.valid_from, None)
    apply_refine(c, new, [old])
    assert old.state == EdgeState.REFINED and old.invalid_at is None and old.refined_by == "n"


def test_llm_fallback_counted_once_per_ambiguous_clash():
    eng, sink = engine()
    eng.ingest(mk("Acme", "CEO_OF", "A", "2019-01-01", "official_0"))
    eng.ingest(mk("Acme", "CEO_OF", "B", "2022-03-01", "official_1"))
    assert eng.llm_calls == 1
    assert eng.f3_events == ["update"]
    assert [e.llm_call for e in sink.events if e.stage == "F3"] == [True]
