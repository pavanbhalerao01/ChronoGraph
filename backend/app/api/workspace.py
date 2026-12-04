from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import new_id, stream_ingest_events, ws
from app.models.api import OpResult, ResetIn, SyntheticIn

router = APIRouter(tags=["workspace"])


@router.get("/workspace")
async def info(request: Request) -> dict:
    return ws(request).info()


@router.post("/workspace/reset", response_model=OpResult)
async def reset(request: Request, body: ResetIn | None = None) -> OpResult:
    w = ws(request)
    mode = (body or ResetIn()).mode
    if mode == "live" and getattr(request.app.state, "live", None) is None:
        raise HTTPException(400, "live mode needs CHRONO_MODE=live at start-up (see README)")
    w.reset(mode)
    return OpResult(counts=w.info())


@router.post("/workspace/load-demo", response_model=OpResult)
async def load_demo(request: Request) -> OpResult:
    w = ws(request)
    batch_id = new_id("b")
    events = w.load_demo(batch_id)
    stream_ingest_events(request, events, batch_id, op="load-demo")
    return OpResult(batch_id=batch_id, counts=w.info())


@router.post("/workspace/load-synthetic", response_model=OpResult)
async def load_synthetic(request: Request, body: SyntheticIn) -> OpResult:
    w = ws(request)
    counts = w.load_synthetic(body.seed, n_companies=body.n_companies, false_rate=body.false_rate,
                              cue_drop=body.cue_drop, news_accuracy=body.news_accuracy, late_rate=body.late_rate)
    return OpResult(counts={**counts, **w.info()})


@router.get("/entities")
async def entities(request: Request) -> list[dict]:
    w = ws(request)
    rels: dict[str, set[str]] = {}
    for e in w.engine.store.all_edges():
        rels.setdefault(e.s, set()).add(e.p)
    return [{"entity": k, "relations": sorted(v)} for k, v in sorted(rels.items())]
