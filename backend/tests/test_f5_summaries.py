from __future__ import annotations

from app.engine.summaries import SummaryManager
from app.engine.timeutil import to_key
from app.engine.types import Edge, EdgeState
from tests.conftest import engine, mk

NOW = to_key("2026-11-01")


def _refresh(eng):
    return eng.summaries.refresh(lambda ent, y: eng.describe(ent, y, NOW))


def test_new_edge_marks_entity_dirty_and_refresh_only_dirty():
    eng, sink = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", "official_0", cue="update"))
    eng.ingest(mk("Globex", "CEO_OF", "Asha", "2021-01-10", "official_0", cue="update"))
    first = _refresh(eng)
    assert {v.scope for v in first} == {"Acme", "Globex"}
    eng.ingest(mk("Acme", "HQ_IN", "Pune", "2016-01-01", "official_0"))
    second = _refresh(eng)
    assert [v.scope for v in second] == ["Acme"]  # Globex untouched -> not regenerated
    assert eng.summaries.dirty_refreshes == 3
    assert eng.summaries.full_rebuild_equivalent == 4  # 2 scopes x 2 rounds


def test_versions_are_closed_and_text_reflects_facts():
    eng, _ = engine()
    eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2019-01-10", "official_0", cue="update"))
    _refresh(eng)
    eng.ingest(mk("Acme", "CEO_OF", "Meera", "2024-01-10", "official_0", cue="update"))
    _refresh(eng)
    vers = eng.summaries.versions["Acme"]
    assert len(vers) == 2 and vers[0].invalid_at == 2 and vers[1].invalid_at is None
    assert "Rahul" in vers[0].text and "Meera" in vers[1].text
    assert not vers[1].dirty


def test_state_change_marks_dirty_and_emits_f5():
    eng, sink = engine()
    for src in ("official_0", "official_1"):
        eng.ingest(mk("Acme", "CEO_OF", "Rahul", "2023-01-10", src, cue="update"))
    _refresh(eng)
    eng.ingest(mk("Acme", "CEO_OF", "Vikram", "2026-09-01", "forum_0"))
    f5 = [e for e in sink.events if e.stage == "F5"]
    assert f5 and "Acme" in f5[-1].detail["scopes"]
    assert eng.summaries.versions["Acme"][-1].dirty


def test_year_scopes_marked_by_interval():
    sm = SummaryManager()
    sm.ensure_scopes("Acme", [2022, 2024])
    sm.refresh(lambda ent, y: (f"{ent} {y}", set()))
    e = Edge("e1", "Acme", "CEO_OF", "X", 20230601, None, state=EdgeState.SUPPORTED)
    scopes = sm.mark(e)
    assert set(scopes) == {"Acme", "Acme@2024"}  # open interval from 2023 reaches 2024, not 2022
