"""SSE trace broadcaster.

Each batch (question batch or ingest operation) has an append-only event log. Producers publish
events with a small delay so the UI can animate; any number of SSE clients can subscribe, and a
reconnecting client resumes after the last ``seq`` it saw (``Last-Event-ID``).
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class BatchLog:
    id: str
    kind: str  # "questions" | "ingest"
    events: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False
    status: str = "running"
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)
    _signal: asyncio.Event | None = None

    def signal(self) -> asyncio.Event:
        if self._signal is None:
            self._signal = asyncio.Event()
        return self._signal


class Broadcaster:
    def __init__(self) -> None:
        self.batches: dict[str, BatchLog] = {}

    def open(self, batch_id: str, kind: str, **meta: Any) -> BatchLog:
        b = BatchLog(batch_id, kind, meta=dict(meta))
        self.batches[batch_id] = b
        return b

    def get(self, batch_id: str) -> BatchLog | None:
        return self.batches.get(batch_id)

    def _wake(self, b: BatchLog) -> None:
        sig = b.signal()
        sig.set()
        b._signal = asyncio.Event()

    def publish(self, batch_id: str, evt: dict[str, Any]) -> None:
        b = self.batches[batch_id]
        b.events.append(evt)
        self._wake(b)

    async def publish_paced(self, batch_id: str, events: list[dict[str, Any]], delay_s: float) -> None:
        for evt in events:
            self.publish(batch_id, evt)
            if delay_s > 0:
                await asyncio.sleep(delay_s)

    def finish(self, batch_id: str, status: str = "done", error: str | None = None) -> None:
        b = self.batches[batch_id]
        b.done, b.status, b.error = True, status, error
        self._wake(b)

    async def stream(self, batch_id: str, after_seq: int = 0) -> AsyncIterator[str]:
        """Yield SSE frames: one ``trace`` frame per event, then a final ``done`` frame."""
        b = self.batches[batch_id]
        i = 0
        while True:
            while i < len(b.events):
                evt = b.events[i]
                i += 1
                if evt.get("seq", 0) <= after_seq:
                    continue
                yield f"id: {evt.get('seq', i)}\nevent: trace\ndata: {json.dumps(evt, default=str)}\n\n"
            if b.done:
                yield f"event: done\ndata: {json.dumps({'status': b.status, 'error': b.error})}\n\n"
                return
            sig = b.signal()
            try:
                await asyncio.wait_for(sig.wait(), timeout=15)
            except TimeoutError:
                yield ": keep-alive\n\n"
