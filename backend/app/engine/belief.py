"""F2 — evidence-weighted belief and learned source trust (SPEC §6).

Disputes are settled by how much *reliable* support each value has, and every settled dispute
feeds back into the reliability of the sources involved. Float expressions are written exactly
as in the prototype so results stay bit-identical.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.engine.types import BALANCE_STATES, Edge, EdgeState, Source

ReliabilityFn = Callable[[str], float]


def reliability(src: Source, k: float, fixed: float | None = None) -> float:
    """r_s = (k·π_s + a_s) / (k + a_s + d_s), Beta-smoothed around the prior."""
    if fixed is not None:
        return fixed
    a = src.prior * k
    b = (1 - src.prior) * k
    return (a + src.agree) / (a + b + src.agree + src.disagree)


def support(e: Edge, r: ReliabilityFn) -> float:
    return sum(r(s) * c for s, c in e.sources.items())


def support_formula(e: Edge, r: ReliabilityFn) -> str:
    parts = [r(s) * c for s, c in e.sources.items()]
    return " + ".join(f"{p:.3f}" for p in parts) + f" = {sum(parts):.3f}"


def state_for(belief: float, is_best: bool, hi: float, lo: float) -> EdgeState:
    if is_best and belief >= hi:
        return EdgeState.SUPPORTED
    if belief < lo:
        return EdgeState.REJECTED
    return EdgeState.CONTESTED


@dataclass
class RebalanceResult:
    open_edges: list[Edge] = field(default_factory=list)
    best: Edge | None = None
    settled: bool = False
    supports: dict[str, str] = field(default_factory=dict)  # edge id -> readable formula
    trust_votes: list[tuple[str, bool]] = field(default_factory=list)  # (source id, agreed?)
    mode: str = "single"  # single | newest_wins | belief


def rebalance(edges: list[Edge], r: ReliabilityFn, f2: bool, hi: float, lo: float,
              vote: Callable[[str, bool], None], explain: bool = False) -> RebalanceResult:
    """Port of prototype ``_rebalance`` for the edges of one key (mutates edges in place).

    ``vote(source_id, agreed)`` is called for every source of every open edge once a dispute
    is settled (best belief ≥ θ_h).
    """
    lst = [e for e in edges if e.state in BALANCE_STATES]
    open_ = [e for e in lst if e.invalid_at is None]
    res = RebalanceResult(open_edges=open_)
    if len(open_) < 2:
        for e in open_:
            e.belief = 1.0
            e.state = EdgeState.SUPPORTED
        return res
    if not f2:  # ablation: newest claim wins
        res.mode = "newest_wins"
        win = max(open_, key=lambda e: e.valid_from)
        for e in open_:
            e.state = EdgeState.SUPPORTED if e is win else EdgeState.REJECTED
            e.belief = 1.0 if e is win else 0.0
        res.best = win
        return res
    res.mode = "belief"
    if explain:
        res.supports = {e.id: support_formula(e, r) for e in open_}
    tot = sum(support(e, r) for e in open_) or 1.0
    for e in open_:
        e.belief = support(e, r) / tot
    best = max(open_, key=lambda e: e.belief)
    res.best = best
    for e in open_:
        e.state = state_for(e.belief, e is best, hi, lo)
    if best.belief >= hi:  # settled -> update trust
        res.settled = True
        for e in open_:
            for s in e.sources:
                agreed = e is best
                vote(s, agreed)
                res.trust_votes.append((s, agreed))
    return res
