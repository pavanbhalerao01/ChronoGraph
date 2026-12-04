"""Question batches (streamed with trace), answers, Compare table and a trace-free explain call."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import bc, new_id, spawn, ws
from app.engine.timeutil import to_key
from app.models.api import BatchIn, CompareIn, ExplainIn
from app.services.answers import answer_question

router = APIRouter(tags=["questions"])


def _answer(w, q: str, t_q, flags: tuple, qid: str, batch_id: str | None) -> tuple[dict[str, Any], list[dict]]:
    """Runs in a worker thread: in live mode planning/writing are real LLM calls that may take minutes,
    and the event loop must keep serving SSE meanwhile. The lock keeps the shared tracer consistent."""
    with w.lock, w.capture(batch_id, qid) as sink:
        rec = answer_question(w, q, t_q, flags, qid)
    return rec, [e.to_dict() for e in sink.events]


@router.post("/questions/batch")
async def run_batch(request: Request, body: BatchIn) -> dict:
    w, b = ws(request), bc(request)
    batch_id = new_id("b")
    t_q = to_key(body.t_q) if body.t_q else None
    delay = (body.delay_ms if body.delay_ms is not None else w.delay_ms) / 1000
    b.open(batch_id, "questions", questions=body.questions, flags=body.flags.model_dump())
    w.answers[batch_id] = []

    async def run() -> None:
        try:
            for i, q in enumerate(body.questions, start=1):
                qid = f"{batch_id}_q{i}"
                rec, events = await asyncio.to_thread(_answer, w, q, t_q, body.flags.key(), qid, batch_id)
                w.answers[batch_id].append(rec)
                await b.publish_paced(batch_id, events, delay)
            b.finish(batch_id)
        except Exception as exc:  # noqa: BLE001 - surfaced to the client via the done frame
            b.finish(batch_id, "error", f"{type(exc).__name__}: {exc}")

    spawn(request, run())
    return {"batch_id": batch_id, "questions": len(body.questions)}


@router.get("/answers/{batch_id}")
async def answers(request: Request, batch_id: str) -> dict:
    w, b = ws(request), bc(request)
    if batch_id not in w.answers:
        raise HTTPException(404, f"unknown batch {batch_id}")
    log = b.get(batch_id)
    return {"batch_id": batch_id, "done": bool(log and log.done), "answers": w.answers[batch_id]}


@router.post("/compare")
async def compare(request: Request, body: CompareIn) -> dict:
    """Questions x systems table. ChronoGraph runs with the requested ablation flags."""
    w = ws(request)
    t_q = to_key(body.t_q) if body.t_q else None
    rows = []
    for i, q in enumerate(body.questions, start=1):
        rec, _ = await asyncio.to_thread(_answer, w, q, t_q, body.flags.key(), f"cmp_{i}", None)
        rows.append(rec)
    return {"flags": body.flags.model_dump(), "rows": rows}


@router.post("/explain")
async def explain(request: Request, body: ExplainIn) -> dict:
    w = ws(request)
    t_q = to_key(body.t_q) if body.t_q else None
    rec, _ = await asyncio.to_thread(_answer, w, body.question, t_q, (True, True, True, True), "explain", None)
    return rec
