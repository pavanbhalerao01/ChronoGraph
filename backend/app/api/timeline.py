from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import ws
from app.engine.registry import normalise
from app.engine.timeutil import to_iso

router = APIRouter(tags=["timeline"])


@router.get("/timeline/{entity}")
async def timeline(request: Request, entity: str, relation: str | None = None) -> dict:
    w = ws(request)
    ent = w.resolve_entity(entity)
    rel = normalise(relation) if relation else None
    eng = w.engine
    edges = [e for e in eng.store.edges_for_subject(ent) if rel is None or e.p == rel]
    if not edges and not eng.store.edges_for_object(ent):
        raise HTTPException(404, f"no facts about {entity}")
    out = []
    for e in sorted(edges, key=lambda x: (x.p, x.period or 0, x.valid_from, x.created)):
        out.append({"id": e.id, "s": e.s, "p": e.p, "o": e.o, "period": e.period,
                    "valid_from": to_iso(e.valid_from), "invalid_at": to_iso(e.invalid_at),
                    "state": str(e.state), "belief": e.belief, "change_type": str(e.change_type or "") or None,
                    "corrected_by": e.corrected_by, "refined_by": e.refined_by, "created": e.created,
                    "sources": [{"id": s, "confidence": c, "reliability": eng.r(s)} for s, c in e.sources.items()]})
    nw = [{"id": e.id, "p": e.p, "o": e.o, "period": e.period, "valid_from": to_iso(e.valid_from),
           "invalid_at": to_iso(e.invalid_at), "state": str(e.state)}
          for k, lst in w.nw.E.items() if k[0] == ent and (rel is None or k[1] == rel) for e in lst]
    return {"entity": ent, "relation": rel, "t_now": to_iso(w.t_now),
            "relations": sorted({e.p for e in eng.store.edges_for_subject(ent)}), "edges": out,
            "newest_wins_edges": nw}


@router.get("/summaries/{entity}")
async def summaries(request: Request, entity: str) -> dict:
    w = ws(request)
    ent = w.resolve_entity(entity)
    sm = w.engine.summaries
    vers = [{"id": v.id, "scope": v.scope, "year": v.year, "text": v.text, "valid_from": v.valid_from,
             "invalid_at": v.invalid_at, "dirty": v.dirty, "covers": sorted(v.covers)} for v in sm.for_entity(ent)]
    pending = sorted(s for s in sm.dirty_scopes if s == ent or s.startswith(ent + "@"))
    return {"entity": ent, "versions": vers, "pending_dirty_scopes": pending,
            "counters": {"rounds": sm.rounds, "dirty_refreshes": sm.dirty_refreshes,
                         "full_rebuild_equivalent": sm.full_rebuild_equivalent}}


@router.post("/summaries/refresh")
async def refresh(request: Request) -> dict:
    w = ws(request)
    n = w.refresh_summaries()
    sm = w.engine.summaries
    return {"refreshed": n, "counters": {"rounds": sm.rounds, "dirty_refreshes": sm.dirty_refreshes,
                                         "full_rebuild_equivalent": sm.full_rebuild_equivalent}}
