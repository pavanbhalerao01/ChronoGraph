"""Experiments 1–8 (SPEC §13.3). Each returns a JSON-serialisable dict; run_all writes it to disk."""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

from app.engine.baselines import LatestDocument, NewestWins
from app.engine.revision import DEFAULT_PRIORS, ChronoEngine, EngineConfig
from app.engine.timeutil import key as d
from app.synth.generator import NOW, build_world, source_table
from app.synth.questions import answer, correct, make_questions

from .metrics import aggregate, calibration, calibration_from_points, evaluate, mcnemar_exact, mean_sd


def cg(**kw) -> Callable[[], ChronoEngine]:
    """ChronoGraph factory for evaluation (cold-start registry, see PROGRESS Phase 2 note 3)."""
    return lambda: ChronoEngine(EngineConfig(seeded_registry=False, **kw))


SYSTEMS: dict[str, Callable[[], Any]] = {
    "NewestWins": NewestWins,
    "LatestDocument": LatestDocument,
    "UniformTrust": cg(fixed_reliability=0.6),
    "LearnedFromUniform": cg(priors={k: 0.5 for k in DEFAULT_PRIORS}),
    "ChronoGraph": cg(),
}
ABLATIONS = {"full": {}, "-F1": {"f1": False}, "-F2": {"f2": False}, "-F3": {"f3": False}, "-F4": {"f4": False}}


def _world(seed: int, **kw):
    claims, gold = build_world(seed=seed, **kw)
    return claims, gold, make_questions(gold, seed)


def exp_main(seeds: list[int], mcnemar_seed: int = 7) -> dict:
    runs: dict[str, list] = defaultdict(list)
    for s in seeds:
        claims, gold, q = _world(s)
        for name, mk in SYSTEMS.items():
            runs[name].append(evaluate(mk(), claims, q, gold))
    out = {"systems": {n: aggregate(r) for n, r in runs.items()}}
    claims, gold, q = _world(mcnemar_seed)
    vec = {n: evaluate(mk(), claims, q, gold) for n, mk in SYSTEMS.items()}
    out["seed7"] = {n: {"acc": r.acc, "n_correct": r.n_correct, "n_questions": r.n_questions,
                        "llm_calls": r.llm_calls, "attack_retention": r.attack_retention,
                        "attacked_companies": r.attacked_companies} for n, r in vec.items()}
    out["mcnemar_seed7"] = {f"ChronoGraph_vs_{n}": mcnemar_exact(vec["ChronoGraph"].vector, vec[n].vector)
                            for n in SYSTEMS if n != "ChronoGraph"}
    return out


def exp_ablation(seeds: list[int]) -> dict:
    runs: dict[str, list] = defaultdict(list)
    for s in seeds:
        claims, gold, q = _world(s)
        for name, kw in ABLATIONS.items():
            runs[name].append(evaluate(cg(**kw)(), claims, q, gold))
    return {"variants": {n: aggregate(r) for n, r in runs.items()}}


def _sweep(param: str, values: list, seeds: list[int], systems: list[str], metric: str = "current_ceo") -> dict:
    rows = {}
    for v in values:
        acc: dict[str, list] = defaultdict(list)
        for s in seeds:
            claims, gold, q = _world(s, **{param: v})
            for n in systems:
                r = evaluate(SYSTEMS[n](), claims, q, gold)
                acc[n].append(r.acc[metric])
                acc[n + ":overall"].append(r.acc["overall"])
        rows[str(v)] = {n: mean_sd(x) for n, x in acc.items()}
    return {"param": param, "metric": metric, "seeds": seeds, "rows": rows}


def exp_attack_sweep(seeds: list[int]) -> dict:
    return _sweep("false_rate", [0.0, 0.1, 0.2, 0.3, 0.4, 0.5], seeds[:3],
                  ["NewestWins", "LatestDocument", "ChronoGraph"])


def exp_noise_sweeps(seeds: list[int]) -> dict:
    sysn = ["NewestWins", "LatestDocument", "ChronoGraph"]
    return {"news_accuracy": _sweep("news_accuracy", [0.99, 0.93, 0.85, 0.75, 0.65], seeds[:3], sysn, "overall"),
            "late_rate": _sweep("late_rate", [0.0, 0.1, 0.3, 0.5], seeds[:3], sysn, "overall")}


def exp_sensitivity(seeds: list[int]) -> dict:
    def run_cfg(label: str, cfg: dict, world: dict) -> dict:
        rs = []
        for s in seeds:
            claims, gold, q = _world(s, **world)
            rs.append(evaluate(cg(**cfg)(), claims, q, gold))
        return {"label": label, **aggregate(rs)}

    thetas = [(0.6, 0.3), (0.7, 0.3), (0.9, 0.3), (0.7, 0.4)]
    return {
        "theta": [run_cfg(f"{h}/{lo}", {"theta_hi": h, "theta_lo": lo}, {}) for h, lo in thetas],
        "prior_k": [run_cfg(f"k={k}", {"prior_k": float(k)}, {}) for k in (2, 10, 20, 50)],
        "cue_drop": [run_cfg(f"cue_drop={c}", {}, {"cue_drop": c}) for c in (0.0, 0.3, 0.6)],
        "seeds": seeds,
    }


def exp_calibration(seeds: list[int], trust_seed: int = 7) -> dict:
    pts, per_seed = [], {}
    for s in seeds:
        claims, gold, q = _world(s)
        r = evaluate(cg()(), claims, q, gold)
        cal = calibration(r.system, gold)
        per_seed[s] = {"ece": cal["ece"], "brier": cal["brier"], "n": cal["n"]}
        gold_sets = {co: {p for p, _ in tl} for co, tl in gold["ceo"].items()}
        pts += [(e.belief, int(e.o in gold_sets.get(e.s, set()))) for e in r.system.store.all_edges()
                if e.p == "CEO_OF" and e.belief < 1.0]
    pooled = calibration_from_points(pts)
    claims, gold, q = _world(trust_seed)
    r = evaluate(cg()(), claims, q, gold)
    eng: ChronoEngine = r.system
    table = source_table()
    trust = {sid: {"prior": table[sid][0], "true_accuracy": table[sid][1], "learned": eng.r(sid),
                   "agree": eng.ensure_source(sid).agree, "disagree": eng.ensure_source(sid).disagree}
             for sid in table}
    confusion: dict[str, Counter] = defaultdict(Counter)
    for kind, typ in eng.f3_log:
        confusion[kind or "unknown"][typ] += 1
    return {"pooled": pooled, "per_seed": per_seed, "trust_seed": trust_seed, "trust": trust,
            "f3_events": dict(Counter(eng.f3_events)),
            "f3_confusion": {k: dict(v) for k, v in sorted(confusion.items())},
            "errors": error_analysis(eng, claims, gold, q)}


def error_analysis(eng, claims, gold: dict, questions, max_examples: int = 5) -> dict:
    by_type: dict[str, dict] = defaultdict(lambda: {"wrong": 0, "no_answer": 0, "examples": []})
    for qq in questions:
        a = answer(eng, qq)
        if correct(qq, a):
            continue
        row = by_type[qq.type]
        if not a:
            row["no_answer"] += 1
        else:
            row["wrong"] += 1
        if len(row["examples"]) < max_examples:
            row["examples"].append({"company": qq.co, "t": qq.t, "gold": sorted(qq.gold) if isinstance(
                qq.gold, frozenset) else qq.gold, "answer": sorted(a) if isinstance(a, set) else a})
    return dict(by_type)


def exp_scaling(sizes: list[int] | None = None, seed: int = 7) -> dict:
    rows = []
    for n in sizes or [60, 200, 500, 1000, 2000]:
        claims, gold = build_world(n_companies=n, seed=seed)
        q = make_questions(gold, seed)
        row: dict[str, Any] = {"n_companies": n, "n_claims": len(claims), "n_questions": len(q)}
        for name in ("NewestWins", "ChronoGraph"):
            r = evaluate(SYSTEMS[name](), claims, q, gold, memory=True)
            row[name] = {"overall": r.acc["overall"], "llm_calls": r.llm_calls, "us_per_claim": r.us_per_claim,
                         "us_per_question": r.us_per_question, "peak_mem_mb": r.peak_mem_mb}
        rows.append(row)
    return {"seed": seed, "rows": rows}


def exp_f5(seed: int = 7) -> dict:
    """Final 12 months in monthly batches: dirty-only summary refresh vs full rebuild."""
    claims, gold = build_world(seed=seed)
    companies = {c.s for c in claims if c.s.startswith("C")}
    eng = ChronoEngine(EngineConfig(seeded_registry=False))
    for c in claims:
        if c.doc_date < d(2025, 11):
            eng.ingest(c)
    eng.dirty.clear()
    eng.summaries.dirty_scopes.clear()
    eng.summaries.dirty_entities.clear()
    new_edge_only = state_aware = full = 0
    t_dirty = t_full = 0.0
    batches = []
    for m in range(12):
        y, mo = (2025, 11 + m) if m < 2 else (2026, m - 1)
        lo, hi = d(y, mo), d(y + (mo == 12), 1 if mo == 12 else mo + 1)
        batch = [c for c in claims if lo <= c.doc_date < hi]
        for c in batch:
            eng.ingest(c)
        a = len({x for x in eng.dirty if x in companies})
        dirty_cos = sorted(x for x in eng.summaries.dirty_entities if x in companies)
        t0 = time.perf_counter()
        for co in dirty_cos:
            eng.describe(co, None, NOW)
        t1 = time.perf_counter()
        for co in sorted(companies):
            eng.describe(co, None, NOW)
        t2 = time.perf_counter()
        t_dirty += t1 - t0
        t_full += t2 - t1
        batches.append({"month": f"{y}-{mo:02d}", "claims": len(batch), "dirty_new_edge_only": a,
                        "dirty_state_aware": len(dirty_cos), "full": len(companies)})
        new_edge_only += a
        state_aware += len(dirty_cos)
        full += len(companies)
        eng.dirty.clear()
        eng.summaries.dirty_scopes.clear()
        eng.summaries.dirty_entities.clear()
    return {"seed": seed, "dirty_refreshes": state_aware, "dirty_refreshes_new_edge_only": new_edge_only,
            "full_refreshes": full, "refresh_seconds_dirty": t_dirty, "refresh_seconds_full": t_full,
            "batches": batches}


EXPERIMENTS: dict[str, Callable[[list[int]], dict]] = {
    "main": exp_main,
    "ablation": exp_ablation,
    "attack_sweep": exp_attack_sweep,
    "noise_sweeps": exp_noise_sweeps,
    "sensitivity": exp_sensitivity,
    "calibration": exp_calibration,
    "scaling": lambda seeds: exp_scaling(),
    "f5": lambda seeds: exp_f5(),
}
