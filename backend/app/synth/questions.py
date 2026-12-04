"""Question generation and scoring — port of ``make_questions``, ``answer``, ``correct``, ``run``."""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from app.engine.query import Hop, QueryPlan
from app.engine.timeutil import key as d
from app.synth.generator import NOW

QTYPES = ("current_ceo", "asof_ceo", "multihop", "board", "hq", "revenue")


@dataclass(frozen=True)
class Question:
    type: str
    co: str
    t: Any  # TimeKey, or the year for revenue questions
    gold: Any  # str, or set[str] for board

    def __iter__(self):  # allow tuple-unpacking like the prototype's tuples
        return iter((self.type, self.co, self.t, self.gold))


def make_questions(gold: dict, seed: int = 11) -> list[Question]:
    q: list[Question] = []
    for co, tl in gold["ceo"].items():
        q.append(Question("current_ceo", co, NOW, tl[-1][0]))
        for (p, st), nxt in zip(tl, tl[1:] + [(None, NOW)], strict=True):
            if st < d(2016, 6):
                continue
            mid = st + (nxt[1] - st) // 2
            q.append(Question("asof_ceo", co, mid, p))
            q.append(Question("multihop", co, mid, gold["emp"][p][0][0]))
        q.append(Question("board", co, NOW, frozenset(gold["board"][co])))
        q.append(Question("hq", co, NOW, gold["hq"][co]))
        for y, v in gold["rev"][co].items():
            q.append(Question("revenue", co, y, v))
    return q


def answer(sys_, q: Question):
    typ, co, t, _ = q
    if typ in ("current_ceo", "asof_ceo"):
        return sys_.at(co, "CEO_OF", t)
    if typ == "multihop":
        return sys_.multihop_prev_employer(co, t)
    if typ == "board":
        return sys_.board(co, t)
    if typ == "hq":
        return sys_.at(co, "HQ_IN", t)
    if typ == "revenue":
        return sys_.at(co, "REVENUE", NOW, period=t)
    raise ValueError(typ)


def correct(q: Question, a) -> bool:
    if q.type == "board":
        return set(a) == set(q.gold)
    return bool(a) and a[0] == q.gold


def plan_for(q: Question) -> QueryPlan:
    """The general QueryPlan equivalent of a structured question (used by the API and tests)."""
    if q.type in ("current_ceo", "asof_ceo"):
        return QueryPlan(q.co, q.t, [Hop("CEO_OF")], qtype="current" if q.type == "current_ceo" else "asof")
    if q.type == "multihop":
        return QueryPlan(q.co, q.t, [Hop("CEO_OF"), Hop("EMPLOYED_BY", time_fn="before_start")], qtype="multihop")
    if q.type == "board":
        return QueryPlan(q.co, q.t, [Hop("BOARD_MEMBER")], qtype="board")
    if q.type == "hq":
        return QueryPlan(q.co, q.t, [Hop("HQ_IN")], qtype="hq")
    return QueryPlan(q.co, NOW, [Hop("REVENUE", period=q.t)], qtype="revenue")


def run(sys_, claims, questions: list[Question]) -> tuple[dict[str, float], dict[str, float]]:
    """Ingest all claims, answer all questions. Returns (accuracy by type + overall, perf)."""
    t0 = time.perf_counter()
    for c in claims:
        sys_.ingest(c)
    t_ing = time.perf_counter() - t0
    res: dict[str, list[bool]] = defaultdict(list)
    t1 = time.perf_counter()
    for q in questions:
        res[q.type].append(correct(q, answer(sys_, q)))
    t_q = time.perf_counter() - t1
    acc = {k: sum(v) / len(v) for k, v in res.items()}
    acc["overall"] = sum(sum(v) for v in res.values()) / sum(len(v) for v in res.values())
    perf = {"ingest_us_per_claim": 1e6 * t_ing / len(claims), "query_us_per_question": 1e6 * t_q / len(questions),
            "llm_calls": sys_.llm_calls,
            "n_correct": sum(sum(v) for v in res.values()), "n_questions": len(questions)}
    return acc, perf


def attack_subset(claims, gold: dict, sys_) -> tuple[float, int]:
    """Current-CEO accuracy on companies that received false forum claims."""
    hit = {c.s for c in claims if c.kind == "false"}
    ok = [sys_.at(co, "CEO_OF", NOW) == [gold["ceo"][co][-1][0]] for co in hit]
    return (sum(ok) / len(ok) if ok else float("nan")), len(ok)

