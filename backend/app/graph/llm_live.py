"""LiveLLM: the engine's LLMPort backed by a real model through a graphiti-core client.

Every operation asks for structured output (a Pydantic model). If the call fails or the answer
does not validate, the deterministic offline rule is used and the verdict says so
(``decided_by="fallback"``), so a flaky model can never stall or silently skew ingestion.

The engine is synchronous; graphiti clients are async. A private event loop on a daemon thread
runs the coroutines, so LiveLLM can be called from FastAPI worker threads.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.engine.llm_port import ChangeVerdict, OfflineLLM, offline_change_rule
from app.engine.planner import UnsupportedQuestion, offline_plan, offline_write
from app.engine.query import Evidence, Hop, QueryPlan
from app.engine.registry import canonical
from app.engine.timeutil import TimeKey, to_iso, to_key
from app.engine.types import Cardinality, ChangeType, Claim, Edge

log = logging.getLogger("chronograph.llm")


@dataclass
class _Message:
    """Stand-in with graphiti's Message shape, for clients used without graphiti-core installed (tests)."""

    role: str
    content: str


def _message_cls() -> Any:
    try:
        from graphiti_core.prompts.models import Message
    except ImportError:
        return _Message
    return Message


class CardinalityOut(BaseModel):
    cardinality: Literal["functional", "multi", "series", "immutable"]
    rationale: str = ""


class ChangeOut(BaseModel):
    type: Literal["update", "correction", "refine", "dispute"]
    rationale: str = ""
    confidence: float = Field(1.0, ge=0, le=1)


class HopOut(BaseModel):
    relation: str
    direction: Literal["out", "in"] = "out"
    time_fn: Literal["query", "before_start", "at_start", "before_end", "same"] = "query"
    period: int | None = None


class PlanOut(BaseModel):
    supported: bool = True
    anchor_entity: str = ""
    qtype: Literal["current", "asof", "multihop", "board", "hq", "revenue", "generic"] = "generic"
    as_of: str | None = Field(None, description="ISO date the question asks about, or null for 'now'")
    hops: list[HopOut] = Field(default_factory=list)


class WriteOut(BaseModel):
    answer: str


SYSTEM = "You are a careful component of a temporal knowledge-graph system. Answer only with the requested JSON."

PLAN_GUIDE = """Relations: CEO_OF (company -> person), EMPLOYED_BY (person -> company),
BOARD_MEMBER (company -> person), HQ_IN (company -> place),
REVENUE (company -> amount, needs period = fiscal year), FOUNDED_ON (company -> date).
time_fn of a hop: "query" = evaluate at the question time; "before_start" = the day before the previous hop's fact
started (use for "before joining"); "at_start" = when the previous fact started; "before_end" = just before it ended;
"same" = same time as previous hop. The first hop always uses "query".
Example: "Where did Acme's 2025 CEO work before joining?" -> anchor_entity "Acme", qtype "multihop", as_of "2025-07-01",
hops [{"relation":"CEO_OF","time_fn":"query"},{"relation":"EMPLOYED_BY","time_fn":"before_start"}].
A bare year means July 1 of that year. If the question is not about these relations set supported=false."""


class LiveLLM:
    def __init__(self, client: Any, counter: Any | None = None, timeout_s: float = 90.0,
                 retry_waits: tuple[float, ...] = (5.0, 15.0, 30.0)) -> None:
        self.client = client
        self.counter = counter
        self.timeout_s = timeout_s
        self.name = f"live:{type(client).__name__}"
        self.fallbacks = 0
        self.retry_waits = retry_waits
        # who produced the last plan / answer text, for the trace's decided_by (SPEC §8)
        self.plan_by = "llm:planner"
        self.write_by = "llm:writer"
        self._offline = OfflineLLM()
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, name="live-llm", daemon=True).start()

    # ------------------------------------------------------------------ plumbing
    def _ask(self, prompt: str, model: type[BaseModel]) -> BaseModel:
        Message = _message_cls()  # noqa: N806
        msgs = [Message(role="system", content=SYSTEM), Message(role="user", content=prompt)]
        deadline = time.monotonic() + self.timeout_s
        for attempt in range(len(self.retry_waits) + 1):
            fut = asyncio.run_coroutine_threadsafe(self.client.generate_response(msgs, response_model=model),
                                                   self._loop)
            try:
                return model.model_validate(fut.result(timeout=max(1.0, deadline - time.monotonic())))
            except Exception as exc:  # noqa: BLE001
                fut.cancel()
                # free-tier keys hit per-minute limits and busy models answer 503: wait and retry within the budget
                transient = _is_transient(exc)
                wait = self.retry_waits[attempt] if attempt < len(self.retry_waits) else None
                if not transient or wait is None or time.monotonic() + wait >= deadline:
                    raise
                log.info("LiveLLM transient error (%s), retrying in %.0fs", exc, wait)
                time.sleep(wait)
        raise RuntimeError("unreachable")

    def _fallback(self, op: str, exc: Exception) -> None:
        self.fallbacks += 1
        log.warning("LiveLLM %s fell back to the offline rule: %s", op, exc)

    # ------------------------------------------------------------------ LLMPort
    def classify_cardinality(self, relation: str, has_period: bool, examples: list[str]) -> Cardinality:
        prompt = (f"Relation type: {relation}. Facts carry a period (e.g. fiscal year): {has_period}.\n"
                  f"Examples: {json.dumps(examples[:5])}\n"
                  "Classify how many objects one subject can have for this relation at the same time:\n"
                  "functional = exactly one at a time (a newer value replaces the old one, e.g. CEO_OF, HQ_IN);\n"
                  "multi = many at once (e.g. BOARD_MEMBER, PRODUCT);\n"
                  "series = one value per period (e.g. REVENUE per year);\n"
                  "immutable = never changes (e.g. FOUNDED_ON).")
        try:
            return Cardinality(self._ask(prompt, CardinalityOut).cardinality)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            self._fallback("classify_cardinality", exc)
            return self._offline.classify_cardinality(relation, has_period, examples)

    def classify_change(self, claim: Claim, new: Edge, live: list[Edge], source_reliability: float,
                        gap: int, min_trust: float) -> ChangeVerdict:
        cur = "; ".join(f"{e.o} (valid from {to_iso(e.valid_from)}, sources {', '.join(e.sources)}, "
                        f"belief {e.belief:.2f})" for e in live)
        prompt = (f"Current value(s) of {new.s} {new.p}: {cur}.\n"
                  f"A new claim says {new.s} {new.p} {new.o} from {to_iso(new.valid_from)} "
                  f"(source {claim.source}, learned reliability {source_reliability:.2f}; "
                  f"document date {to_iso(claim.doc_date)}).\n"
                  "Is this an UPDATE (the world changed: a later, credible new value), a CORRECTION (the old value "
                  "was wrong from the start), a REFINE (same thing stated more precisely), or a DISPUTE "
                  f"(a conflicting claim that should be settled by evidence)? Sources below reliability {min_trust} "
                  "cannot cause an update on their own.")
        try:
            out = self._ask(prompt, ChangeOut)
            t = ChangeType(out.type)  # type: ignore[attr-defined]
            if t == ChangeType.UPDATE and source_reliability < min_trust:
                return ChangeVerdict(ChangeType.DISPUTE, f"model said update but source trust {source_reliability:.2f} "
                                     f"< {min_trust}: treated as dispute", out.confidence, "llm")  # type: ignore[attr-defined]
            return ChangeVerdict(t, out.rationale or "model verdict", out.confidence, "llm")  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            self._fallback("classify_change", exc)
            v = offline_change_rule(new, live, source_reliability, gap, min_trust)
            v.decided_by = "fallback"
            return v

    def plan(self, question: str, t_q: TimeKey) -> QueryPlan:
        prompt = f"Today is {to_iso(t_q)}.\n{PLAN_GUIDE}\nQuestion: {question}\nReturn the query plan."
        try:
            out: PlanOut = self._ask(prompt, PlanOut)  # type: ignore[assignment]
            if not out.supported or not out.hops or not out.anchor_entity:
                raise UnsupportedQuestion("the model marked this question as unsupported")
            hops = [Hop(canonical(h.relation)[0], h.direction, h.time_fn, h.period) for h in out.hops]
            hops[0].time_fn = "query"
            t = to_key(date.fromisoformat(out.as_of[:10])) if out.as_of else t_q
            self.plan_by = "llm:planner"
            return QueryPlan(out.anchor_entity, t, hops, qtype=out.qtype)
        except Exception as exc:  # noqa: BLE001
            self._fallback("plan", exc)
            self.plan_by = "fallback:rule:template"  # reason is in the server log
            return offline_plan(question, t_q)  # raises UnsupportedQuestion if the templates do not match either

    def write(self, question: str, evidence: Evidence) -> str:
        packet = {
            "question": question, "as_of": to_iso(evidence.plan.t_q), "no_information": evidence.no_information,
            "values": evidence.values, "alternative_answers": evidence.branches,
            "hops": [{"entity": h.entity, "relation": h.relation, "time": to_iso(h.t), "time_fn": h.time_fn,
                      "chosen": [_edge(e) for e in h.chosen], "contested": [_edge(e) for e in h.contested]}
                     for h in evidence.hops],
        }
        prompt = ("Write a 1-3 sentence answer using ONLY this evidence packet. Cite source ids and valid-from dates "
                  "in brackets. If any value is contested, say so and name the contested values with their belief. "
                  "If no_information is true, say the graph has no valid fact for that date.\n"
                  f"{json.dumps(packet, ensure_ascii=False)}")
        try:
            text = self._ask(prompt, WriteOut).answer  # type: ignore[attr-defined]
            problem = writer_problem(text, evidence)
            if problem:
                raise ValueError(f"answer text rejected: {problem}")
            self.write_by = "llm:writer"
            return text
        except Exception as exc:  # noqa: BLE001
            self._fallback("write", exc)
            self.write_by = "fallback:writer:offline"
            return offline_write(question, evidence)

    def close(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)


_TRANSIENT = ("rate limit", "ratelimit", "429", "500", "502", "503", "504", "unavailable", "high demand",
              "overloaded", "resource_exhausted", "quota", "servererror", "internal", "timeout", "deadline")


def _is_transient(exc: BaseException) -> bool:
    """Walks the cause chain: graphiti re-raises provider errors as a bare ``Exception from e``."""
    seen = 0
    e: BaseException | None = exc
    while e is not None and seen < 8:
        text = f"{type(e).__name__} {e}".lower()
        if any(k in text for k in _TRANSIENT):
            return True
        e = e.__cause__ or e.__context__
        seen += 1
    return False


is_transient = _is_transient


_NEGATIVE = ("no valid fact", "no information", "no data", "not available", "unknown", "does not have")


def writer_problem(text: str, ev: Evidence) -> str | None:
    """Faithfulness guard for the LLM writer: the sentence must state exactly what the evidence says.

    The answer values come from the engine; the model only phrases them. Text that drops a value or
    claims there is no information while values exist is rejected (observed with a small Gemini model).
    """
    low = text.lower()
    if ev.no_information or not ev.values:
        return None
    missing = [v for v in ev.values if v.lower() not in low]
    if missing:
        return f"does not mention {', '.join(missing)}"
    if any(n in low for n in _NEGATIVE):
        return "claims there is no information although the evidence has values"
    return None


def _edge(e: Edge) -> dict[str, Any]:
    return {"value": e.o, "state": str(e.state), "belief": round(e.belief, 3), "valid_from": to_iso(e.valid_from),
            "valid_to": to_iso(e.invalid_at) if e.invalid_at else None, "sources": sorted(e.sources)}
