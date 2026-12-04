from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import bc

router = APIRouter(tags=["trace"])


@router.get("/trace/{batch_id}/stream")
async def stream(request: Request, batch_id: str, last_event_id: str | None = Header(None),
                 after: int | None = Query(None, description="resume after this seq (manual reconnect)")
                 ) -> StreamingResponse:
    b = bc(request)
    if b.get(batch_id) is None:
        raise HTTPException(404, f"unknown batch {batch_id}")
    if after is None:
        after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
    return StreamingResponse(b.stream(batch_id, after), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/trace/{batch_id}")
async def replay(request: Request, batch_id: str) -> dict:
    log = bc(request).get(batch_id)
    if log is None:
        raise HTTPException(404, f"unknown batch {batch_id}")
    return {"batch_id": batch_id, "kind": log.kind, "done": log.done, "status": log.status, "error": log.error,
            "meta": log.meta, "events": log.events}


@router.get("/batches")
async def batches(request: Request) -> list[dict]:
    return [{"batch_id": k, "kind": v.kind, "done": v.done, "status": v.status, "n_events": len(v.events),
             "meta": v.meta} for k, v in bc(request).batches.items()]
