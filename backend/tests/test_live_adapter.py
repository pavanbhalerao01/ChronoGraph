"""Live-mode components that need no network or database: Graphiti edge conversion, cue lexicon,
relation direction, LiveLLM structured output + fallbacks (fake client), live start-up errors."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.engine.cues import detect_cue, hedge_confidence, year_in
from app.engine.query import Evidence, Hop, QueryPlan
from app.engine.registry import canonical
from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.timeutil import to_key
from app.engine.types import Cardinality, ChangeType, Cue, EdgeState
from app.graph.graphiti_adapter import CallCounter, cue_for, edges_to_claims, orient, revenue_claims
from app.graph.llm_live import LiveLLM
from app.services.live import LiveService, provider_problem
from app.services.workspace import Workspace
from tests.conftest import mk


@dataclass
class Node:
    uuid: str
    name: str


@dataclass
class GEdge:
    uuid: str
    source_node_uuid: str
    target_node_uuid: str
    name: str
    fact: str
    valid_at: datetime | None = None
    invalid_at: datetime | None = None
    expired_at: datetime | None = None
    episodes: list[str] = field(default_factory=list)


NODES = [Node("n1", "Acme"), Node("n2", "Rahul Mehta"), Node("n3", "Zenith Labs"), Node("n4", "12 Cr")]
REF = datetime(2025, 9, 15, 12, tzinfo=UTC)


# ---------------------------------------------------------------- relation direction + cue lexicon
@pytest.mark.parametrize("raw,expected", [
    # an exact canonical name is taken in canonical direction (observed with real Gemini extraction)
    ("IS_CEO_OF", ("CEO_OF", True)), ("CEO_OF", ("CEO_OF", False)), ("BOARD_MEMBER", ("BOARD_MEMBER", False)),
    ("HAS_CEO", ("CEO_OF", False)),
    ("WORKS_AT", ("EMPLOYED_BY", False)), ("PREVIOUSLY_WORKED_AT", ("EMPLOYED_BY", False)),
    ("BOARD_MEMBER_OF", ("BOARD_MEMBER", True)), ("HEADQUARTERED_IN", ("HQ_IN", False)),
    ("HAS_REVENUE", ("REVENUE", False)), ("ACQUIRED_BY", ("ACQUIRED_BY", False)),
])
def test_canonical_relation_and_direction(raw, expected):
    assert canonical(raw) == expected


def test_canonical_ceo_of_is_inverse_but_normalise_keeps_offline_behaviour():
    from app.engine.registry import normalise
    # offline structured claims already use (company, CEO_OF, person); only extracted text phrases flip
    assert normalise("CEO_OF") == "CEO_OF"


@pytest.mark.parametrize("text,cue", [
    ("Acme appointed Rahul Mehta as CEO.", Cue.UPDATE),
    ("Acme restated its 2024 revenue to 12 Cr.", Cue.CORRECTION),
    ("Correction: the revenue was misstated.", Cue.CORRECTION),
    ("More precisely, the office is in Tech Park, Pune.", Cue.REFINE),
    ("Vikram Das is the CEO of Acme.", Cue.NONE),
    ("Acme's board was renamed", Cue.NONE),  # word boundary: "renamed" is not "named"
])
def test_cue_lexicon(text, cue):
    assert detect_cue(text)[0] == cue


def test_cue_fact_sentence_beats_context_and_correction_beats_update():
    assert detect_cue("Acme restated revenue after it appointed a new CFO")[0] == Cue.CORRECTION
    assert detect_cue("Rahul Mehta leads Acme", "Earlier, Acme appointed a new CFO.")[0] == Cue.UPDATE


def test_hedges_and_years():
    assert hedge_confidence("Vikram Das is reportedly the new CEO") == 0.6
    assert hedge_confidence("In May 2025 Acme named Rahul CEO") == 1.0
    assert year_in("revenue for FY2024 was 12 Cr") == 2024
    assert year_in("no year here") is None


# ---------------------------------------------------------------- Graphiti edges -> claims
def test_edges_to_claims_flips_direction_maps_time_and_period():
    edges = [
        GEdge("e1", "n2", "n1", "IS_CEO_OF", "Rahul Mehta was appointed CEO of Acme in January 2023",
              valid_at=datetime(2023, 1, 10, tzinfo=UTC), episodes=["ep-uuid"]),
        GEdge("e2", "n1", "n4", "HAS_REVENUE", "Acme restated its FY2024 revenue to 12 Cr", episodes=["ep-uuid"]),
        GEdge("e3", "n2", "n3", "WORKED_AT", "Rahul Mehta reportedly worked at Zenith Labs",
              valid_at=datetime(2018, 3, 1, tzinfo=UTC), episodes=["ep-uuid"]),
        GEdge("old", "n1", "n2", "CEO_OF", "older fact", episodes=["other-episode"]),
    ]
    ext = edges_to_claims(NODES, edges, source_id="news_0", reference_time=REF, episode_text="",
                          episode_id="ep_1", episode_uuid="ep-uuid")
    assert len(ext.facts) == 4 and len(ext.claims) == 3
    ceo, rev, emp = ext.claims
    assert (ceo.s, ceo.p, ceo.o, ceo.valid_from, ceo.cue) == ("Acme", "CEO_OF", "Rahul Mehta", 20230110, Cue.UPDATE)
    assert ceo.doc_date == 20250915 and ceo.source == "news_0" and ceo.episode_id == "ep_1"
    # no valid_at -> the episode's reference time; series relation gets its period from the fact text
    assert (rev.p, rev.o, rev.period, rev.valid_from, rev.cue) == ("REVENUE", "12 Cr", 2024, 20250915, Cue.CORRECTION)
    assert (emp.p, emp.confidence, emp.period) == ("EMPLOYED_BY", 0.6, None)
    assert ext.facts[3].skipped and ext.facts[0].claim["flipped"] is True


def test_extracted_claims_drive_the_engine():
    """Claims produced from Graphiti edges go through the same rules as structured ones."""
    eng = ChronoEngine(EngineConfig())
    seq = [
        (GEdge("a", "n2", "n1", "CEO_OF", "Rahul Mehta became CEO of Acme", datetime(2023, 1, 10, tzinfo=UTC)),
         "official_0", datetime(2023, 1, 12, tzinfo=UTC)),
        (GEdge("a2", "n2", "n1", "IS_CEO_OF", "Rahul Mehta leads Acme as CEO", datetime(2023, 1, 10, tzinfo=UTC)),
         "news_0", datetime(2023, 2, 1, tzinfo=UTC)),
        (GEdge("b", "n5", "n1", "CEO_OF", "Vikram Das is the new CEO of Acme", datetime(2026, 9, 1, tzinfo=UTC)),
         "forum_0", datetime(2026, 9, 1, tzinfo=UTC)),
    ]
    nodes = NODES + [Node("n5", "Vikram Das")]
    for i, (e, src, ref) in enumerate(seq):
        for c in edges_to_claims(nodes, [e], source_id=src, reference_time=ref, episode_text=e.fact,
                                 episode_id=f"ep{i}").claims:
            eng.ingest(c)
    states = {e.o: e.state for e in eng.store.get_edges(("Acme", "CEO_OF"))}
    # support 0.9 + 0.7 vs 0.4 -> belief 0.8 >= theta_hi: the forum claim is rejected
    assert states == {"Rahul Mehta": EdgeState.SUPPORTED, "Vikram Das": EdgeState.REJECTED}


def test_call_counter_counts_generate_response():
    class Client:
        async def generate_response(self, msgs, response_model=None):
            return {"ok": True}

    cc = CallCounter()
    cl = cc.wrap(Client())
    asyncio.run(cl.generate_response([]))
    asyncio.run(cl.generate_response([]))
    assert cc.calls == 2


# ---------------------------------------------------------------- LiveLLM with a fake graphiti client
class FakeClient:
    """Returns canned JSON per response model; ``fail`` makes every call raise."""

    def __init__(self, answers: dict[str, dict], fail: bool = False) -> None:
        self.answers, self.fail, self.prompts = answers, fail, []

    async def generate_response(self, messages, response_model=None, **kw):
        self.prompts.append(messages[-1].content)
        if self.fail:
            raise RuntimeError("provider down")
        return self.answers[response_model.__name__]


@pytest.fixture
def live_llm():
    made = []

    def make(answers=None, fail=False):
        cc = CallCounter()
        llm = LiveLLM(cc.wrap(FakeClient(answers or {}, fail)), cc, timeout_s=5)
        made.append(llm)
        return llm, cc

    yield make
    for m in made:
        m.close()


def _ctx():
    eng = ChronoEngine(EngineConfig())
    eng.ingest(mk("Acme", "CEO_OF", "Rahul Mehta", "2023-01-10", "official_0"))
    eng.ingest(mk("Acme", "CEO_OF", "Vikram Das", "2026-09-01", "news_0"))
    lst = eng.store.get_edges(("Acme", "CEO_OF"))
    return mk("Acme", "CEO_OF", "Vikram Das", "2026-09-01", "news_0"), lst[1], [lst[0]]


def test_live_llm_structured_outputs(live_llm):
    llm, cc = live_llm({
        "CardinalityOut": {"cardinality": "multi", "rationale": "many advisors"},
        "ChangeOut": {"type": "update", "rationale": "new appointment", "confidence": 0.9},
        "PlanOut": {"anchor_entity": "Acme", "qtype": "multihop", "as_of": "2025-07-01",
                    "hops": [{"relation": "IS_CEO_OF", "time_fn": "same"},
                             {"relation": "WORKED_AT", "time_fn": "before_start"}]},
        "WriteOut": {"answer": "Zenith Labs [news_0, 2018-03-01]."},
    })
    assert llm.classify_cardinality("ADVISOR", False, []) == Cardinality.MULTI
    claim, new, live = _ctx()
    v = llm.classify_change(claim, new, live, 0.8, 5000, 0.6)
    assert (v.type, v.decided_by, v.confidence) == (ChangeType.UPDATE, "llm", 0.9)
    # a low-trust source can never be turned into an update by the model
    assert llm.classify_change(claim, new, live, 0.4, 5000, 0.6).type == ChangeType.DISPUTE
    plan = llm.plan("Where did Acme's 2025 CEO work before joining?", to_key("2026-11-01"))
    assert plan.anchor_entity == "Acme" and plan.t_q == 20250701 and plan.qtype == "multihop"
    assert [(h.relation, h.time_fn) for h in plan.hops] == [("CEO_OF", "query"), ("EMPLOYED_BY", "before_start")]
    ev = Evidence(QueryPlan("Acme", 20250701, [Hop("CEO_OF")], "current"))
    assert llm.write("q", ev).startswith("Zenith Labs") and cc.calls == 5 and llm.fallbacks == 0


def test_live_llm_falls_back_to_offline_rules(live_llm):
    llm, cc = live_llm(fail=True)
    assert llm.classify_cardinality("BOARD_MEMBER", False, []) == Cardinality.MULTI
    claim, new, live = _ctx()
    v = llm.classify_change(claim, new, live, 0.8, 5000, 0.6)
    assert v.decided_by == "fallback" and v.type == ChangeType.UPDATE  # offline rule: later year + trusted
    plan = llm.plan("Who is Acme's CEO now?", to_key("2026-11-01"))
    assert plan.qtype == "current" and plan.hops[0].relation == "CEO_OF"
    assert llm.fallbacks == 3 and cc.calls == 3


def test_live_llm_invalid_json_falls_back(live_llm):
    llm, _ = live_llm({"ChangeOut": {"type": "replace"}})  # not a valid change type
    claim, new, live = _ctx()
    assert llm.classify_change(claim, new, live, 0.8, 5000, 0.6).decided_by == "fallback"


def test_engine_with_live_llm_counts_and_traces(live_llm):
    llm, cc = live_llm({"ChangeOut": {"type": "dispute", "rationale": "conflicting report", "confidence": 0.7}})
    from app.engine.trace import ListSink, Tracer
    sink = ListSink()
    eng = ChronoEngine(EngineConfig(), llm=llm, tracer=Tracer(sink))
    eng.ingest(mk("Acme", "CEO_OF", "Rahul Mehta", "2023-01-10", "official_0"))
    eng.ingest(mk("Acme", "CEO_OF", "Vikram Das", "2026-09-01", "news_0"))
    f3 = [e for e in sink.events if e.stage == "F3"]
    assert eng.llm_calls == 1 and cc.calls == 1
    assert f3[0].detail["rationale"] == "conflicting report" and f3[0].llm_call


# ---------------------------------------------------------------- live start-up without services
def test_provider_problem_messages():
    s = SimpleNamespace(llm_provider="openai", openai_api_key="", google_api_key="", anthropic_api_key="",
                        llm_model="")
    assert "OPENAI_API_KEY" in provider_problem(s)
    s.openai_api_key = "x"
    assert provider_problem(s) is None
    s.llm_provider = "anthropic"
    s.anthropic_api_key = "y"
    s.openai_api_key = ""
    assert "embeddings" in provider_problem(s)
    s.llm_provider = "ollama"
    assert "LLM_MODEL" in provider_problem(s)


def test_live_service_reports_unreachable_neo4j_and_keeps_offline_engine():
    s = SimpleNamespace(neo4j_uri="bolt://127.0.0.1:1", neo4j_user="neo4j", neo4j_password="x",
                        llm_provider="openai", openai_api_key="", google_api_key="", anthropic_api_key="",
                        llm_model="", ollama_base_url="", embedding_model="", graphiti_telemetry_enabled=False)
    w = Workspace(mode="live")
    svc = LiveService(s, w)
    try:
        svc.start()
        assert svc.problem and ("Neo4j not reachable" in svc.problem or "live dependencies" in svc.problem)
        assert svc.neo4j_status().startswith("unavailable")
        w.load_demo()  # structured ingestion still works in memory
        assert w.info()["n_claims"] == 15
    finally:
        svc.close()


def test_workspace_engine_factory_is_used_on_reset():
    w = Workspace()
    made = []

    def factory(cfg, tracer):
        made.append(cfg)
        return ChronoEngine(cfg, tracer=tracer)

    w.engine_factory = factory
    w.load_demo()
    assert len(made) == 1 and w.info()["n_claims"] == 15


# ---------------------------------------------------------------- fixes found with real Gemini extraction
def test_orient_reads_company_from_fact_text():
    fact = "Nimbus Robotics appointed Meera Iyer as chief executive officer"
    assert orient("CEO_OF", "Nimbus Robotics", "Meera Iyer", fact) == ("Nimbus Robotics", "Meera Iyer", False)
    fact = "Meera Iyer serves as the chief executive officer of Nimbus Robotics"
    assert orient("CEO_OF", "Meera Iyer", "Nimbus Robotics", fact) == ("Nimbus Robotics", "Meera Iyer", True)
    assert orient("BOARD_MEMBER", "Anil Kapoor", "Nimbus Robotics", "Anil Kapoor sits on Nimbus Robotics's board")[2]
    assert orient("EMPLOYED_BY", "Meera Iyer", "Orion Systems", "x")[:2] == ("Meera Iyer", "Orion Systems")


def test_cue_only_from_sentences_about_the_fact():
    text = ("Nimbus Robotics has appointed Meera Iyer as CEO. Before joining, Iyer worked at Orion Systems. "
            "Nimbus Robotics is headquartered in Bengaluru.")
    assert cue_for("Nimbus Robotics is headquartered in Bengaluru", text, "Nimbus Robotics", "Bengaluru") == Cue.NONE
    assert cue_for("Meera Iyer is CEO of Nimbus Robotics", text, "Nimbus Robotics", "Meera Iyer") == Cue.UPDATE


def test_revenue_pattern_fills_what_graphiti_misses():
    from datetime import date
    text = ("Correction: Nimbus Robotics has restated its fiscal year 2024 revenue to 36 Cr after an audit "
            "found that one contract had been booked twice.")
    got = revenue_claims(text, ["Nimbus Robotics"], source_id="official_0", ref=date(2025, 10, 5), episode_id="ep3",
                         have=set())
    assert len(got) == 1
    c = got[0][1]
    assert (c.s, c.p, c.o, c.period, c.cue, c.valid_from) == ("Nimbus Robotics", "REVENUE", "36 Cr", 2024,
                                                              Cue.CORRECTION, 20241231)
    assert revenue_claims(text, ["Nimbus Robotics"], source_id="x", ref=date(2025, 10, 5), episode_id="e",
                          have={("Nimbus Robotics", 2024)}) == []


def test_live_llm_retries_transient_errors(live_llm):
    class Flaky:
        def __init__(self):
            self.n = 0

        async def generate_response(self, messages, response_model=None, **kw):
            self.n += 1
            if self.n < 3:
                raise RuntimeError("Rate limit exceeded. Please try again later.")
            return {"cardinality": "multi"}

    cl = Flaky()
    llm = LiveLLM(cl, None, timeout_s=10, retry_waits=(0.01, 0.01, 0.01))
    try:
        assert llm.classify_cardinality("ADVISOR", False, []) == Cardinality.MULTI
        assert cl.n == 3 and llm.fallbacks == 0
    finally:
        llm.close()


def test_transient_detection_walks_graphiti_cause_chain():
    from app.graph.llm_live import is_transient

    try:
        try:
            raise RuntimeError("ServerError 503 UNAVAILABLE: high demand")
        except RuntimeError as inner:
            raise Exception from inner  # graphiti's gemini client re-raises like this
    except Exception as outer:
        assert is_transient(outer)
    assert not is_transient(ValueError("invalid relation"))


def test_writer_guard_rejects_unfaithful_text(live_llm):
    from app.graph.llm_live import writer_problem
    ev = Evidence(QueryPlan("Acme", 20240701, [Hop("REVENUE", period=2024)], "revenue"), values=["36 Cr"])
    assert writer_problem("Acme's 2024 revenue was 36 Cr [official_0].", ev) is None
    assert writer_problem("There is no valid fact for 2024 revenue; 36 Cr is valid only from 2025.", ev)
    assert writer_problem("Acme's revenue was 40 Cr.", ev)
    llm, _ = live_llm({"WriteOut": {"answer": "There is no valid fact for that date."}})
    text = llm.write("What was Acme's 2024 revenue?", ev)
    assert "36 Cr" in text and llm.fallbacks == 1  # offline writer used instead


def test_trace_labels_reflect_live_planner_and_fallback(live_llm):
    llm, _ = live_llm({"PlanOut": {"anchor_entity": "Acme", "qtype": "current",
                                   "hops": [{"relation": "CEO_OF"}]},
                       "WriteOut": {"answer": "nothing useful"}})
    from app.engine.trace import ListSink
    from app.services.answers import answer_question
    w = Workspace()
    w.load_demo()
    w.engine.llm = llm
    sink = ListSink()
    w.tracer.sink = sink
    answer_question(w, "Who is Acme's CEO now?", None, (True, True, True, True), "q1")
    by = {e.stage: e.decided_by for e in sink.events if e.stage in ("PLAN", "ANSWER")}
    assert by["PLAN"] == "llm:planner"
    assert by["ANSWER"].startswith("fallback:writer:offline")  # "nothing useful" omits Rahul Mehta
