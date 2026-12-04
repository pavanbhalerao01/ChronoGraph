"""Answering one question with ChronoGraph and both baselines; ground truth when the workspace knows it."""
from __future__ import annotations

from typing import Any

from app.engine.baselines import baseline_answer
from app.engine.planner import UnsupportedQuestion
from app.engine.query import Evidence, QueryPlan
from app.engine.timeutil import TimeKey, to_iso
from app.engine.timeutil import key as tkey
from app.services.workspace import Workspace
from app.synth.demo_acme import DEMO_TRUTH


def plan_dict(p: QueryPlan) -> dict[str, Any]:
    return {"qtype": p.qtype, "anchor_entity": p.anchor_entity, "t_q": to_iso(p.t_q),
            "hops": [{"relation": h.relation, "direction": h.direction, "time_fn": h.time_fn, "period": h.period}
                     for h in p.hops]}


def evidence_dict(eng, ev: Evidence) -> dict[str, Any]:
    return {"values": ev.values, "no_information": ev.no_information, "branches": ev.branches,
            "hops": [{"index": h.index, "entity": h.entity, "relation": h.relation, "t": to_iso(h.t),
                      "time_fn": h.time_fn, "cardinality": h.cardinality,
                      "chosen": [eng._edge_brief(e) for e in h.chosen],
                      "candidates": [eng._edge_brief(e) for e in h.candidates],
                      "contested": [eng._edge_brief(e) for e in h.contested]} for h in ev.hops]}


def truth_for(ws: Workspace, plan: QueryPlan) -> list[str] | None:
    """The correct answer when the workspace's data comes with ground truth (demo story / generator)."""
    period = plan.hops[0].period if plan.hops else None
    if ws.kind == "demo":
        key = (plan.qtype if plan.qtype != "asof" else "none", plan.anchor_entity, period)
        return DEMO_TRUTH.get(key)
    if ws.kind != "synthetic" or ws.gold is None:
        return None
    g, co, t = ws.gold, plan.anchor_entity, plan.t_q
    if plan.qtype in ("current", "asof", "multihop"):
        tl = g["ceo"].get(co)
        if not tl:
            return None
        cur = [p for p, start in tl if start <= t]
        if not cur:
            return None
        return [cur[-1]] if plan.qtype != "multihop" else [g["emp"][cur[-1]][0][0]]
    if plan.qtype == "board":
        return sorted(g["board"][co]) if co in g["board"] and t >= tkey(2025, 6) else None
    if plan.qtype == "hq":
        return [g["hq"][co]] if co in g["hq"] else None
    if plan.qtype == "revenue":
        v = g["rev"].get(co, {}).get(period)
        return [v] if v is not None else None
    return None


def is_correct(values: list[str], truth: list[str] | None, qtype: str) -> bool | None:
    if truth is None:
        return None
    if qtype == "board":
        return sorted(values) == sorted(truth)
    return bool(values) and values[0] == truth[0]


def answer_question(ws: Workspace, question: str, t_q: TimeKey | None, flags: tuple, qid: str) -> dict[str, Any]:
    eng = ws.engine_for(flags)
    t_q = t_q or ws.t_now
    rec: dict[str, Any] = {"id": qid, "question": question, "t_q": to_iso(t_q),
                           "flags": dict(zip(("f1", "f2", "f3", "f4"), flags, strict=True))}
    tr = ws.tracer
    try:
        plan = eng.llm.plan(question, t_q)
    except UnsupportedQuestion as exc:
        rec["error"] = str(exc)
        tr.emit("PLAN", f"Cannot plan: {exc}", detail={"question": question, "error": str(exc)},
                decided_by="rule:template")
        return rec
    plan.anchor_entity = ws.resolve_entity(plan.anchor_entity)
    rec["plan"] = plan_dict(plan)
    tr.emit("PLAN", f"{plan.qtype}: {len(plan.hops)} hop(s) from {plan.anchor_entity} as of {to_iso(plan.t_q)}",
            detail={"question": question, **rec["plan"]}, decided_by=getattr(eng.llm, "plan_by", "rule:template"),
            llm_call=hasattr(eng.llm, "plan_by"))
    prev_tracer = eng.tracer
    eng.tracer = tr  # ablation replicas trace into the same batch
    try:
        ev = eng.execute(plan)
    finally:
        eng.tracer = prev_tracer
    text = eng.llm.write(question, ev)
    truth = truth_for(ws, plan)
    rec["truth"] = truth
    rec["chronograph"] = {**evidence_dict(eng, ev), "text": text,
                          "correct": is_correct(ev.values, truth, plan.qtype)}
    tr.emit("ANSWER", text, detail={"values": ev.values, "no_information": ev.no_information,
                                    "branches": ev.branches, "correct": rec["chronograph"]["correct"],
                                    "truth": truth},
            edge_ids=[e.id for e in ev.edges], beliefs={e.id: round(e.belief, 4) for e in ev.edges},
            decided_by=getattr(eng.llm, "write_by", "writer:offline"), llm_call=hasattr(eng.llm, "write_by"))
    rec["baselines"] = {}
    for sys_ in (ws.nw, ws.ld):
        bev = baseline_answer(sys_, plan)
        ok = is_correct(bev.values, truth, plan.qtype)
        rec["baselines"][sys_.name] = {"label": sys_.label, "values": bev.values, "correct": ok,
                                       "no_information": bev.no_information}
        tr.emit("BASELINE", f"{sys_.label}: {', '.join(bev.values) or 'no answer'}",
                detail={"system": sys_.name, "values": bev.values, "correct": ok,
                        "global_time": to_iso(plan.t_q)}, decided_by="baseline")
    rec["llm_calls"] = {"chronograph_ingest": eng.llm_calls, "chronograph_question": 0,
                        "newest_wins_ingest": ws.nw.llm_calls}
    return rec
