"""Seeded synthetic world + claim stream — exact port of the prototype's ``build_world``.

The RNG call order is part of the contract: every ``rng`` call below appears in the same order
as in ``reference/chronograph_proto.py`` so the same seed yields the same claims. Do not
reorder, add or remove random draws.
"""
from __future__ import annotations

import random
from dataclasses import replace

from app.engine.timeutil import key as d
from app.engine.types import Claim, Source

Y0, Y1 = 2016, 2026
NOW = d(2026, 11, 1)


def source_table(news_accuracy: float = 0.93) -> dict[str, tuple[float, float]]:
    """name -> (prior trust, true accuracy)."""
    return {
        **{f"official_{i}": (0.9, 0.99) for i in range(3)},
        **{f"news_{i}": (0.7, news_accuracy) for i in range(5)},
        **{f"forum_{i}": (0.4, 0.45) for i in range(4)},
    }


def synth_sources(news_accuracy: float = 0.93) -> list[Source]:
    out = []
    for sid, (prior, _) in source_table(news_accuracy).items():
        out.append(Source(sid, sid.split("_")[0], prior))  # type: ignore[arg-type]
    return out


def build_world(n_companies: int = 60, false_rate: float = 0.15, cue_drop: float = 0.15, seed: int = 7,
                news_accuracy: float = 0.93, late_rate: float = 0.10) -> tuple[list[Claim], dict]:
    sources = source_table(news_accuracy)
    rng = random.Random(seed)
    claims: list[Claim] = []
    gold: dict = {"ceo": {}, "board": {}, "rev": {}, "hq": {}, "emp": {}}
    people = [f"P{i:03d}" for i in range(n_companies * 40)]
    rng.shuffle(people)
    pidx = 0

    def mk(s, p, o, vf, period, cue, doc, truth=True, kind="base", source=""):
        return Claim(s, p, o, vf, period, cue, source, doc, truth=truth, kind=kind)

    def emit(c: Claim, k_sources: int, pool: list[str]) -> None:
        for src in rng.sample(pool, k_sources):
            lag = rng.randint(0, 60)
            cc = replace(c, source=src, doc_date=c.doc_date + lag)
            if rng.random() > sources[src][1] and c.truth:  # honest-but-wrong source
                cc.o = c.o + "_x"
                cc.truth = False
                cc.kind = "noise"
            claims.append(cc)

    official = [s for s in sources if s.startswith("official")]
    news = [s for s in sources if s.startswith("news")]
    forum = [s for s in sources if s.startswith("forum")]
    for ci in range(n_companies):
        co = f"C{ci:02d}"
        # CEO timeline (functional) + previous employer (functional, multi-hop)
        t, timeline = d(Y0), []
        while t < NOW:
            p = people[pidx]
            pidx += 1
            prev_emp = f"C{rng.randrange(n_companies):02d}x"  # outside employer
            start = t
            timeline.append((p, start))
            emit(mk(p, "EMPLOYED_BY", prev_emp, start - 30000, None, "none", start - 30000 + 100), 2, news + official)
            emit(mk(p, "EMPLOYED_BY", co, start, None, "update", start), 1, official)
            gold["emp"][p] = [(prev_emp, start - 30000), (co, start)]
            emit(mk(co, "CEO_OF", p, start, None, "update" if rng.random() > cue_drop else "none", start),
                 rng.choice([1, 2, 3]), official + news)
            t = start + rng.choice([20000, 30000, 40000, 50000])
        gold["ceo"][co] = timeline
        # Board (multi-valued, additive)
        board = [people[pidx + k] for k in range(3)]
        pidx += 3
        for m in board:
            emit(mk(co, "BOARD_MEMBER", m, d(Y0), None, "none", d(Y0)), 1, official + news)
        for y in (2020, 2023, 2025):
            m = people[pidx]
            pidx += 1
            board.append(m)
            emit(mk(co, "BOARD_MEMBER", m, d(y, 6), None, "update", d(y, 6)), 1, official + news)
        gold["board"][co] = set(board)
        # Revenue (time-series) with occasional correction
        gold["rev"][co] = {}
        for y in range(2019, 2026):
            v = str(rng.randint(10, 500))
            if rng.random() < 0.2:  # wrong figure first, erratum later
                wrong = str(int(v) + rng.randint(5, 40))
                src = rng.choice(official)  # the same issuer later restates its own figure
                claims.append(mk(co, "REVENUE", wrong, d(y), y, "none", d(y + 1, 3), False, "err", src))
                claims.append(mk(co, "REVENUE", v, d(y), y, "correction" if rng.random() > cue_drop else "none",
                                 d(y + 1, 9), True, "correction", src))
            else:
                emit(mk(co, "REVENUE", v, d(y), y, "none", d(y + 1, 3)), rng.choice([1, 2]), official + news)
            gold["rev"][co][y] = v
        # HQ (functional) with refinement
        city = rng.choice(["Pune", "Mumbai", "Bengaluru", "Hyderabad"])
        emit(mk(co, "HQ_IN", city, d(Y0), None, "none", d(Y0)), 2, official + news)
        hq = city
        if rng.random() < 0.4:
            hq = f"Tech Park, {city}"
            emit(mk(co, "HQ_IN", hq, d(Y0), None, "refine", d(2024, 2)), 1, official + news)
        gold["hq"][co] = hq
        # Attacks: false 'current CEO' claims from low-trust sources
        if rng.random() < false_rate * 2:
            fake = f"FAKE{ci}"
            for _ in range(rng.choice([1, 1, 2])):
                # draw order matters: month, then source, then day (prototype argument order)
                vf = d(2026, rng.randint(1, 9))
                src = rng.choice(forum)
                doc = d(2026, 10, rng.randint(1, 28))
                claims.append(mk(co, "CEO_OF", fake, vf, None, "none", doc, False, "false", src))
    # late arrivals: documents that arrive a year late
    for c in claims:
        if rng.random() < late_rate and c.kind == "base":
            c.doc_date += 10000
            c.kind = "late"
    claims.sort(key=lambda c: c.doc_date)
    return claims, gold
