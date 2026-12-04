"""Sources, episodes (claim ingestion), the false-source attack button, and the F1 registry."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import new_id, stream_ingest_events, ws
from app.engine.registry import normalise
from app.engine.revision import source_type_of
from app.engine.timeutil import to_key
from app.engine.types import Cardinality, Claim, Source
from app.models.api import AttackIn, EpisodeIn, OpResult, RegistryPut, SourceIn, SourceOut, SourcePatch

router = APIRouter(tags=["sources"])


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(request: Request) -> list[dict]:
    return ws(request).sources()


@router.post("/sources", response_model=SourceOut, status_code=201)
async def create_source(request: Request, body: SourceIn) -> dict:
    w = ws(request)
    if w.engine.store.get_source(body.id):
        raise HTTPException(409, f"source {body.id} already exists")
    typ = body.type if body.type != "other" else source_type_of(body.id)
    prior = body.prior if body.prior is not None else w.engine.cfg.priors.get(typ, 0.5)
    src = Source(body.id, typ, prior, name=body.name)  # type: ignore[arg-type]
    w.add_sources([src])
    return w.source_out(w.engine.store.get_source(body.id))


@router.patch("/sources/{source_id}", response_model=SourceOut)
async def patch_source(request: Request, source_id: str, body: SourcePatch) -> dict:
    w = ws(request)
    src = w.engine.store.get_source(source_id)
    if src is None:
        raise HTTPException(404, f"unknown source {source_id}")
    src.prior = body.prior
    w.engine.store.put_source(src)  # persistent stores need the write; in-memory it is a no-op re-put
    w.version += 1  # ablation replicas must pick up the new prior
    w._record_trust()
    return w.source_out(src)


def _claim(c, default_source: str | None, episode_id: str) -> Claim:
    src = c.source or default_source
    if not src:
        raise HTTPException(422, "each claim needs a source (or give source_id on the episode)")
    return Claim(c.s, normalise(c.p), c.o, to_key(c.valid_from), c.period, c.cue, src,
                 to_key(c.doc_date or c.valid_from), c.confidence, episode_id=episode_id)


@router.post("/episodes", response_model=OpResult)
async def post_episode(request: Request, body: EpisodeIn) -> OpResult:
    w = ws(request)
    if body.claims is None:
        if w.mode != "live":
            raise HTTPException(400, "offline mode: post structured claims; free text needs CHRONO_MODE=live")
        live = getattr(request.app.state, "live", None)
        if live is None:
            raise HTTPException(503, "live mode is not configured (see README: live mode)")
        return await live.ingest_text(request, body)
    episode_id = new_id("ep")
    claims = [_claim(c, body.source_id, episode_id) for c in body.claims]
    batch_id = new_id("b")
    events = w.ingest(claims, batch_id=batch_id)
    w.episodes += 1
    stream_ingest_events(request, events, batch_id, op="episode")
    return OpResult(batch_id=batch_id, counts=w.info(), detail={"episode_id": episode_id, "claims": len(claims)})


@router.post("/attack", response_model=OpResult)
async def attack(request: Request, body: AttackIn | None = None) -> OpResult:
    """Inject a false claim from a (new) low-trust source — the demo's red button."""
    w = ws(request)
    body = body or AttackIn()
    if w.engine.store.get_source(body.source_id) is None:
        typ = source_type_of(body.source_id)
        w.add_sources([Source(body.source_id, typ, w.engine.cfg.priors.get(typ, 0.5),  # type: ignore[arg-type]
                              name=f"Injected {typ} source")])
    t = to_key(body.valid_from)
    c = Claim(body.subject, normalise(body.relation), body.object, t, None, "none", body.source_id,
              max(t, w.t_now if w.kind != "synthetic" else t), episode_id=new_id("attack"))
    batch_id = new_id("b")
    events = w.ingest([c], batch_id=batch_id)
    stream_ingest_events(request, events, batch_id, op="attack")
    return OpResult(batch_id=batch_id, counts=w.info(), detail={"claim": events[0]["claim"] if events else None})


@router.get("/registry")
async def get_registry(request: Request) -> list[dict]:
    return [{"relation": e.relation, "cardinality": str(e.cardinality), "origin": e.origin}
            for e in ws(request).engine.registry.all()]


@router.put("/registry/{relation}")
async def put_registry(request: Request, relation: str, body: RegistryPut) -> dict:
    w = ws(request)
    rel = normalise(relation)
    if any(e.p == rel for e in w.engine.store.all_edges()):
        note = "applies to claims ingested from now on; existing edges keep their keys"
    else:
        note = "no edges yet for this relation"
    e = w.engine.registry.set(rel, Cardinality(body.cardinality), "manual")
    return {"relation": e.relation, "cardinality": str(e.cardinality), "origin": e.origin, "note": note}
