"""Shared router helpers: access to the app-level Workspace and Broadcaster."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import Request

from app.services.broadcaster import Broadcaster
from app.services.workspace import Workspace, new_id


def ws(request: Request) -> Workspace:
    return request.app.state.workspace


def bc(request: Request) -> Broadcaster:
    return request.app.state.broadcaster


def spawn(request: Request, coro) -> None:
    """Run a background coroutine, keeping a reference so it is not garbage-collected."""
    tasks: set = request.app.state.tasks
    t = asyncio.create_task(coro)
    tasks.add(t)
    t.add_done_callback(tasks.discard)


def stream_ingest_events(request: Request, events: list[dict[str, Any]], batch_id: str, **meta: Any) -> None:
    """Publish trace events of an ingest operation as a paced SSE batch."""
    b = bc(request)
    b.open(batch_id, "ingest", **meta)

    async def run() -> None:
        await b.publish_paced(batch_id, events, ws(request).delay_ms / 1000)
        b.finish(batch_id)

    spawn(request, run())


__all__ = ["ws", "bc", "spawn", "stream_ingest_events", "new_id"]
