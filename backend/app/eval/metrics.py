"""Evaluation metrics (SPEC §13.2). Every number reported by the harness is computed here."""
from __future__ import annotations

import math
import statistics
import time
import tracemalloc
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.synth.generator import NOW
from app.synth.questions import QTYPES, Question, answer, correct


@dataclass
class RunResult:
    acc: dict[str, float]
    n_correct: int
    n_questions: int
    llm_calls: int
    us_per_claim: float
    us_per_question: float
    peak_mem_mb: float | None = None
    vector: list[bool] = field(default_factory=list)  # per-question correctness (for McNemar)
    attack_retention: float | None = None
    attacked_companies: int = 0
    system: Any = None


def evaluate(sys_, claims, questions: list[Question], gold: dict | None = None, memory: bool = False) -> RunResult:
    """Ingest everything, answer everything, time both phases."""
    if memory:
        tracemalloc.start()
    t0 = time.perf_counter()
    for c in claims:
        sys_.ingest(c)
    t_ing = time.perf_counter() - t0
    res: dict[str, list[bool]] = defaultdict(list)
    vec = []
    t1 = time.perf_counter()
    for q in questions:
        ok = correct(q, answer(sys_, q))
        res[q.type].append(ok)
        vec.append(ok)
    t_q = time.perf_counter() - t1
    peak = None
    if memory:
        peak = tracemalloc.get_traced_memory()[1] / 1e6
        tracemalloc.stop()
    acc = {k: sum(v) / len(v) for k, v in res.items()}
    acc["overall"] = sum(vec) / len(vec)
    out = RunResult(acc, sum(vec), len(vec), sys_.llm_calls, 1e6 * t_ing / max(1, len(claims)),
                    1e6 * t_q / max(1, len(questions)), peak, vec, system=sys_)
    if gold is not None:
        out.attack_retention, out.attacked_companies = robustness(sys_, claims, gold)
    return out


def robustness(sys_, claims, gold: dict) -> tuple[float | None, int]:
    """Current-CEO accuracy on companies that received false forum claims."""
    hit = sorted({c.s for c in claims if c.kind == "false"})
    ok = [sys_.at(co, "CEO_OF", NOW) == [gold["ceo"][co][-1][0]] for co in hit]
    return (sum(ok) / len(ok) if ok else None), len(ok)


def mean_sd(xs: list[float]) -> dict[str, float | None]:
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"mean": None, "sd": None, "n": 0}
    return {"mean": statistics.mean(xs), "sd": statistics.stdev(xs) if len(xs) > 1 else 0.0, "n": len(xs)}


def aggregate(runs: list[RunResult]) -> dict[str, Any]:
    keys = list(QTYPES) + ["overall"]
    return {
        "acc": {k: mean_sd([r.acc.get(k) for r in runs]) for k in keys},
        "llm_calls": mean_sd([r.llm_calls for r in runs]),
        "attack_retention": mean_sd([r.attack_retention for r in runs]),
        "us_per_claim": mean_sd([r.us_per_claim for r in runs]),
        "us_per_question": mean_sd([r.us_per_question for r in runs]),
        "per_seed_overall": [r.acc["overall"] for r in runs],
    }


def mcnemar_exact(a: list[bool], b: list[bool]) -> dict[str, float | int]:
    """Exact two-sided McNemar test (binomial on discordant pairs, p = 0.5)."""
    assert len(a) == len(b)
    n01 = sum(1 for x, y in zip(a, b, strict=True) if x and not y)  # a right, b wrong
    n10 = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    n = n01 + n10
    if n == 0:
        return {"a_only": 0, "b_only": 0, "p": 1.0}
    k = min(n01, n10)
    cdf = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return {"a_only": n01, "b_only": n10, "p": min(1.0, 2 * cdf)}


def calibration(engine, gold: dict, n_bins: int = 5) -> dict[str, Any]:
    """Belief calibration on disputed CEO edges (belief < 1), prototype binning.

    Returns per-bin counts, mean confidence and accuracy, plus ECE and Brier score.
    """
    gold_sets = {co: {p for p, _ in tl} for co, tl in gold["ceo"].items()}
    pts: list[tuple[float, int]] = []
    for e in engine.store.all_edges():
        if e.p != "CEO_OF" or e.belief >= 1.0:
            continue
        pts.append((e.belief, int(e.o in gold_sets.get(e.s, set()))))
    return calibration_from_points(pts, n_bins)


def calibration_from_points(pts: list[tuple[float, int]], n_bins: int = 5) -> dict[str, Any]:
    bins: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for b, y in pts:
        bins[min(int(b * n_bins), n_bins - 1)].append((b, y))
    n = len(pts)
    rows, ece = [], 0.0
    for i in range(n_bins):
        xs = bins.get(i, [])
        if not xs:
            rows.append({"bin": f"{i / n_bins:.1f}-{(i + 1) / n_bins:.1f}", "n": 0, "conf": None, "acc": None})
            continue
        conf = sum(b for b, _ in xs) / len(xs)
        acc = sum(y for _, y in xs) / len(xs)
        ece += len(xs) / n * abs(acc - conf)
        rows.append({"bin": f"{i / n_bins:.1f}-{(i + 1) / n_bins:.1f}", "n": len(xs), "conf": conf, "acc": acc})
    brier = sum((b - y) ** 2 for b, y in pts) / n if n else None
    return {"bins": rows, "ece": ece if n else None, "brier": brier, "n": n}
