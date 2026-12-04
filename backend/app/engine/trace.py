"""Decision trace (SPEC §8).

Every state-changing decision produces a :class:`TraceEvent`. The engine talks to a
:class:`Tracer`, which stamps ids/sequence numbers and forwards to a :class:`TraceSink`.
When the sink is disabled (evaluation runs), the engine skips building events entirely so the
hot path costs nothing extra.
"""
from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

STAGES = ("INGEST", "F1", "F3", "F2", "CORROBORATE", "F5", "PLAN", "F4", "ANSWER", "BASELINE")


@dataclass
class TraceEvent:
    id: str
    batch_id: str | None
    question_id: str | None
    seq: int
    ts: str
    stage: str
    title: str
    detail: dict[str, Any] = field(default_factory=dict)
    edge_ids: list[str] = field(default_factory=list)
    claim: dict[str, Any] | None = None
    states_before: dict[str, str] = field(default_factory=dict)
    states_after: dict[str, str] = field(default_factory=dict)
    beliefs: dict[str, float] = field(default_factory=dict)
    trust_changes: dict[str, list[float]] = field(default_factory=dict)
    decided_by: str | None = None
    llm_call: bool = False
    cypher: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TraceSink(Protocol):
    def emit(self, evt: TraceEvent) -> None: ...


class NullSink:
    enabled = False

    def emit(self, evt: TraceEvent) -> None:  # pragma: no cover - never called
        pass


class ListSink:
    enabled = True

    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, evt: TraceEvent) -> None:
        self.events.append(evt)

    def stages(self) -> list[str]:
        return [e.stage for e in self.events]


class CallbackSink:
    enabled = True

    def __init__(self, fn: Callable[[TraceEvent], None]) -> None:
        self.fn = fn

    def emit(self, evt: TraceEvent) -> None:
        self.fn(evt)


class JsonlSink:
    enabled = True

    def __init__(self, path: str) -> None:
        self.path = path

    def emit(self, evt: TraceEvent) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(evt.to_dict(), default=str) + "\n")


class FanoutSink:
    enabled = True

    def __init__(self, *sinks: TraceSink) -> None:
        self.sinks = list(sinks)

    def emit(self, evt: TraceEvent) -> None:
        for s in self.sinks:
            s.emit(evt)


class Tracer:
    """Stamps events with batch/question context and a global sequence number."""

    _ids = itertools.count(1)

    def __init__(self, sink: TraceSink | None = None) -> None:
        self.sink: TraceSink = sink or NullSink()
        self.batch_id: str | None = None
        self.question_id: str | None = None
        self.seq = 0

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.sink, "enabled", True))

    def context(self, batch_id: str | None = None, question_id: str | None = None) -> None:
        self.batch_id, self.question_id = batch_id, question_id

    def emit(self, stage: str, title: str, **kw: Any) -> TraceEvent | None:
        if not self.enabled:
            return None
        self.seq += 1
        evt = TraceEvent(
            id=f"evt_{next(self._ids)}",
            batch_id=self.batch_id,
            question_id=self.question_id,
            seq=self.seq,
            ts=datetime.now(UTC).isoformat(timespec="milliseconds"),
            stage=stage,
            title=title,
            **kw,
        )
        self.sink.emit(evt)
        return evt


# Equivalent Cypher for each store operation, shown in the UI's collapsible Cypher block.
# The live Neo4jStore runs these (graph/cypher/*.cypher); offline mode performs the same
# operation on the in-memory store.
CYPHER_READ_KEY = (
    "MATCH (s:Entity {name:$s})-[f:FACT {name:$p}]->(o:Entity)\n"
    "WHERE $period IS NULL OR f.period = $period\nRETURN f, o.name AS object ORDER BY f.created_at"
)
CYPHER_WRITE_EDGE = (
    "MERGE (s:Entity {name:$s}) MERGE (o:Entity {name:$o})\n"
    "CREATE (s)-[:FACT {id:$id, name:$p, valid_at:$valid_from, invalid_at:$invalid_at,\n"
    "  state:$state, belief:$belief, period:$period, sources_json:$sources}]->(o)"
)
CYPHER_UPDATE_EDGES = (
    "UNWIND $edges AS e\nMATCH ()-[f:FACT {id:e.id}]->()\n"
    "SET f.state = e.state, f.belief = e.belief, f.invalid_at = e.invalid_at, f.change_type = e.change_type"
)
CYPHER_UPDATE_TRUST = (
    "UNWIND $sources AS x\nMATCH (src:Source {id:x.id})\n"
    "SET src.agree = x.agree, src.disagree = x.disagree, src.reliability = x.r"
)
CYPHER_AS_OF = (
    "MATCH (s:Entity {name:$s})-[f:FACT {name:$p}]->(o:Entity)\n"
    "WHERE f.state IN ['SUPPORTED','CONTESTED','SUPERSEDED','REFINED']\n"
    "  AND f.valid_at <= $t AND (f.invalid_at IS NULL OR f.invalid_at > $t)\n"
    "RETURN o.name, f.belief, f.state, f.valid_at ORDER BY f.belief DESC, f.valid_at DESC"
)
