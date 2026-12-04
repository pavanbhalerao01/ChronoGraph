from __future__ import annotations

from app.engine.llm_port import OfflineLLM
from app.engine.registry import SEED, RelationRegistry, normalise, rivals
from app.engine.types import Cardinality, Edge
from tests.conftest import engine, mk


def test_seed_entries_exist_with_seed_origin():
    reg = RelationRegistry()
    for rel in ("CEO_OF", "EMPLOYED_BY", "HQ_IN", "BOARD_MEMBER", "PRODUCT", "REVENUE", "FOUNDED_ON"):
        assert reg.peek(rel) == SEED[rel]
        assert reg.entries[rel].origin == "seed"
    assert reg.peek("BOARD_MEMBER") == Cardinality.MULTI
    assert reg.peek("REVENUE") == Cardinality.SERIES
    assert reg.peek("FOUNDED_ON") == Cardinality.IMMUTABLE


def test_normalise_synonyms_and_upper_snake():
    assert normalise("Chief Executive of") == "CEO_OF"
    assert normalise("CEO of") == "CEO_OF"
    assert normalise("headquartered in") == "HQ_IN"
    assert normalise("works for") == "EMPLOYED_BY"
    assert normalise("Employed by.") == "EMPLOYED_BY"
    assert normalise("acquired by!") == "ACQUIRED_BY"
    assert normalise("CEO_OF") == "CEO_OF"


def test_offline_cardinality_rule():
    llm = OfflineLLM()
    assert llm.classify_cardinality("ADVISORY_MEMBER", False, []) == Cardinality.MULTI
    assert llm.classify_cardinality("HAS_SUBSIDIARY", False, []) == Cardinality.MULTI
    assert llm.classify_cardinality("SALES_PRODUCT", False, []) == Cardinality.MULTI
    assert llm.classify_cardinality("PROFIT", True, []) == Cardinality.SERIES
    assert llm.classify_cardinality("ACQUIRED_BY", False, []) == Cardinality.FUNCTIONAL


def test_cold_registry_learns_same_cardinalities_as_seed_for_synthetic_relations():
    """The evaluation's cold-start registry must agree with the seed table (keeps results identical)."""
    llm = OfflineLLM()
    for rel, has_period in (("CEO_OF", False), ("EMPLOYED_BY", False), ("HQ_IN", False),
                            ("BOARD_MEMBER", False), ("REVENUE", True)):
        assert llm.classify_cardinality(rel, has_period, []) == SEED[rel]


def test_unknown_relation_one_llm_call_cached_and_traced():
    eng, sink = engine()
    eng.ingest(mk("Acme", "ACQUIRED_BY", "Globex", "2024-01-01", "news_0"))
    eng.ingest(mk("Acme", "ACQUIRED_BY", "Globex", "2024-01-01", "news_1"))
    assert eng.llm_calls == 1
    assert eng.registry.entries["ACQUIRED_BY"].origin == "llm"
    f1 = [e for e in sink.events if e.stage == "F1" and e.llm_call]
    assert len(f1) == 1 and f1[0].detail["cardinality"] == "functional"


def test_seeded_relation_costs_no_llm_call():
    eng, _ = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "official_0", cue="update"))
    assert eng.llm_calls == 0


def test_manual_override_sets_origin_manual():
    reg = RelationRegistry()
    e = reg.set("HQ_IN", Cardinality.MULTI)
    assert e.origin == "manual" and reg.peek("HQ_IN") == Cardinality.MULTI


def test_rivals():
    a = Edge("e1", "Acme", "CEO_OF", "A", 20190101, None, invalid_at=None)
    b = Edge("e2", "Acme", "CEO_OF", "B", 20230101, None, invalid_at=None)
    closed = Edge("e3", "Acme", "CEO_OF", "C", 20100101, None, invalid_at=20150101)
    k = ("Acme", "CEO_OF")
    assert rivals(a, b, Cardinality.FUNCTIONAL, k, k)
    assert not rivals(a, closed, Cardinality.FUNCTIONAL, k, k)
    assert rivals(a, closed, Cardinality.IMMUTABLE, k, k)
    assert not rivals(a, b, Cardinality.MULTI, k, k)
    assert not rivals(a, b, Cardinality.FUNCTIONAL, k, ("Acme", "CEO_OF", 2024))


def test_f1_off_everything_functional_and_revenue_keyed_by_subject_relation():
    eng, _ = engine(f1=False)
    eng.ingest(mk("Acme", "REVENUE", "10", "2023-01-01", "official_0", period=2023))
    eng.ingest(mk("Acme", "REVENUE", "14", "2024-01-01", "official_0", period=2024))
    assert len(eng.store.get_edges(("Acme", "REVENUE"))) == 2
    assert eng.store.get_edges(("Acme", "REVENUE", 2023)) == []
    assert eng.llm_calls == 1  # the second figure looks like an ambiguous clash -> classifier
    eng.ingest(mk("Acme", "BOARD_MEMBER", "A", "2016-01-01", "official_0"))
    eng.ingest(mk("Acme", "BOARD_MEMBER", "B", "2020-06-01", "official_0", cue="update"))
    # without F1 a new board member supersedes the old one
    assert [e.state for e in eng.store.get_edges(("Acme", "BOARD_MEMBER"))][0] == "SUPERSEDED"
