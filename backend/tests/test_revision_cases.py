"""The 10 named revision scenarios of SPEC §17.1 — one test each."""
from __future__ import annotations

from app.engine.query import Hop, QueryPlan
from app.engine.timeutil import to_key
from app.engine.types import EdgeState
from tests.conftest import engine, mk

T_NOW = to_key("2026-11-01")


def states(eng, s, p, period=None):
    key = (s, p, period) if period is not None else (s, p)
    return {e.o: e.state for e in eng.store.get_edges(key)}


def test_case1_new_board_member_does_not_close_existing():
    eng, _ = engine()
    for m in ("Asha", "Bilal", "Chen"):
        eng.ingest(mk("Acme", "BOARD_MEMBER", m, "2016-01-01", "official_0"))
    eng.ingest(mk("Acme", "BOARD_MEMBER", "Divya", "2025-06-01", "official_0", cue="update"))
    assert set(states(eng, "Acme", "BOARD_MEMBER").values()) == {EdgeState.SUPPORTED}
    assert all(e.invalid_at is None for e in eng.store.get_edges(("Acme", "BOARD_MEMBER")))
    assert eng.board("Acme", T_NOW) == {"Asha", "Bilal", "Chen", "Divya"}
    assert eng.board("Acme", to_key("2024-01-01")) == {"Asha", "Bilal", "Chen"}


def test_case2_revenue_years_never_conflict():
    eng, sink = engine()
    eng.ingest(mk("Acme", "REVENUE", "10", "2023-01-01", "official_0", period=2023))
    eng.ingest(mk("Acme", "REVENUE", "14", "2024-01-01", "official_0", period=2024))
    assert eng.at("Acme", "REVENUE", T_NOW, period=2023) == ["10"]
    assert eng.at("Acme", "REVENUE", T_NOW, period=2024) == ["14"]
    assert "F3" not in sink.stages()  # never classified as a clash


def test_case3_ceo_change_with_appointed_cue_is_update():
    eng, sink = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2019-01-01", "official_0", cue="update"))
    eng.ingest(mk("Acme", "CEO_OF", "Meera", "2023-01-10", "official_0", cue="update"))
    st = states(eng, "Acme", "CEO_OF")
    assert st == {"Rahul": EdgeState.SUPERSEDED, "Meera": EdgeState.SUPPORTED}
    old = eng.store.get_edges(("Acme", "CEO_OF"))[0]
    assert old.invalid_at == to_key("2023-01-10")
    assert eng.at("Acme", "CEO_OF", to_key("2022-06-01")) == ["Rahul"]
    assert eng.at("Acme", "CEO_OF", T_NOW) == ["Meera"]
    f3 = [e for e in sink.events if e.stage == "F3"][0]
    assert f3.detail["type"] == "update" and f3.decided_by == "rule:cue" and not f3.llm_call


def test_case4_restated_revenue_is_correction_and_issuer_not_penalised():
    eng, sink = engine()
    eng.ingest(mk("Acme", "REVENUE", "14", "2024-01-01", "official_0", period=2024, doc="2025-03-01"))
    r_before = eng.r("official_0")
    eng.ingest(mk("Acme", "REVENUE", "12", "2024-01-01", "official_0", cue="correction", period=2024,
                  doc="2025-09-01"))
    st = states(eng, "Acme", "REVENUE", 2024)
    assert st == {"14": EdgeState.RETRACTED, "12": EdgeState.SUPPORTED}
    assert eng.at("Acme", "REVENUE", T_NOW, period=2024) == ["12"]
    assert eng.r("official_0") == r_before
    old = eng.store.get_edges(("Acme", "REVENUE", 2024))[0]
    assert old.corrected_by == eng.store.get_edges(("Acme", "REVENUE", 2024))[1].id
    assert [e.detail["type"] for e in sink.events if e.stage == "F3"] == ["correction"]


def test_case5_hq_refinement_answers_specific_value():
    eng, _ = engine()
    eng.ingest(mk("Acme", "HQ_IN", "Pune", "2016-01-01", "official_0"))
    eng.ingest(mk("Acme", "HQ_IN", "Tech Park, Pune", "2016-01-01", "news_0", cue="refine", doc="2024-02-01"))
    assert states(eng, "Acme", "HQ_IN") == {"Pune": EdgeState.REFINED, "Tech Park, Pune": EdgeState.SUPPORTED}
    assert eng.at("Acme", "HQ_IN", T_NOW) == ["Tech Park, Pune"]


def test_case6_single_forum_claim_vs_three_sources_is_rejected_and_forum_trust_drops():
    eng, sink = engine()
    for src in ("official_0", "official_1", "news_0"):
        eng.ingest(mk("Acme", "CEO_OF", "Rahul Mehta", "2023-01-10", src, cue="update"))
    r_forum = eng.r("forum_0")
    eng.ingest(mk("Acme", "CEO_OF", "Vikram Das", "2026-09-01", "forum_0"))
    st = states(eng, "Acme", "CEO_OF")
    assert st == {"Rahul Mehta": EdgeState.SUPPORTED, "Vikram Das": EdgeState.REJECTED}
    assert eng.r("forum_0") < r_forum
    assert eng.at("Acme", "CEO_OF", T_NOW) == ["Rahul Mehta"]
    f3 = [e for e in sink.events if e.stage == "F3"][-1]
    assert f3.detail["type"] == "dispute" and f3.llm_call  # ambiguous -> classifier
    f2 = [e for e in sink.events if e.stage == "F2"][-1]
    assert f2.detail["settled"] and "forum_0" in f2.trust_changes
    assert " = " in next(iter(f2.detail["support"].values()))  # readable support formula


def _restate_ten_times(exempt: bool) -> float:
    eng, _ = engine(trace=False, self_correction_exemption=exempt)
    for y in range(2010, 2020):
        eng.ingest(mk("Acme", "REVENUE", "100", f"{y}-01-01", "official_0", period=y, doc=f"{y + 1}-03-01"))
        eng.ingest(mk("Acme", "REVENUE", "90", f"{y}-01-01", "official_0", cue="correction", period=y,
                      doc=f"{y + 1}-09-01"))
    return eng.r("official_0")


def test_case7_self_correction_exemption_protects_issuer_trust():
    with_rule = _restate_ten_times(True)
    without_rule = _restate_ten_times(False)
    assert abs(with_rule - 0.9) < 1e-9  # unchanged prior
    assert without_rule < 0.5  # (9 + 0) / (10 + 10) = 0.45 without the exemption
    assert abs(without_rule - 0.45) < 1e-9


def test_case8_two_ceos_same_date_with_update_cue_is_dispute():
    eng, sink = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "official_0", cue="update"))
    eng.ingest(mk("Acme", "CEO_OF", "Vikram", "2023-01-10", "news_0", cue="update"))
    f3 = [e for e in sink.events if e.stage == "F3"][-1]
    assert f3.detail["type"] == "dispute" and f3.decided_by == "rule:same_date"
    assert EdgeState.SUPERSEDED not in states(eng, "Acme", "CEO_OF").values()


def test_case9_late_arriving_older_update_closed_at_newer_start():
    eng, _ = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Meera", "2023-01-10", "official_0", cue="update"))
    # document about an earlier appointment arrives later
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2019-01-01", "official_1", cue="update", doc="2024-01-01"))
    by_o = {e.o: e for e in eng.store.get_edges(("Acme", "CEO_OF"))}
    assert by_o["Rahul"].invalid_at == to_key("2023-01-10")
    assert by_o["Meera"].invalid_at is None and by_o["Meera"].state == EdgeState.SUPPORTED
    assert eng.at("Acme", "CEO_OF", to_key("2020-01-01")) == ["Rahul"]
    assert eng.at("Acme", "CEO_OF", T_NOW) == ["Meera"]


def _two_hop_world(f4: bool):
    eng, sink = engine(f4=f4)
    eng.ingest(mk("Rahul", "EMPLOYED_BY", "Zenith Labs", "2018-01-01", "news_0"))
    eng.ingest(mk("Rahul", "EMPLOYED_BY", "Acme", "2023-01-10", "official_0", cue="update"))
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "official_0", cue="update"))
    return eng, sink


def test_case10_two_hop_before_joining_uses_before_start():
    eng, sink = _two_hop_world(True)
    t = to_key("2025-07-01")
    assert eng.multihop_prev_employer("Acme", t) == ["Zenith Labs"]
    plan = QueryPlan("Acme", t, [Hop("CEO_OF"), Hop("EMPLOYED_BY", time_fn="before_start")], qtype="multihop")
    ev = eng.execute(plan)
    assert ev.values == ["Zenith Labs"] and ev.hops[1].t == to_key("2023-01-10") - 1
    assert [e.detail["time_fn"] for e in sink.events if e.stage == "F4"] == ["query", "before_start"]
    eng_off, _ = _two_hop_world(False)
    assert eng_off.multihop_prev_employer("Acme", t) == ["Acme"]
    assert eng_off.execute(plan).values == ["Acme"]
