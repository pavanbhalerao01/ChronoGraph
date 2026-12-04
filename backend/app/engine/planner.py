"""Offline planner (template matcher) and writer (template sentence with citations), SPEC §7.3.

The live mode replaces both with LLM calls; offline they must be deterministic and must never
guess: unknown wording is an error, missing facts produce an explicit "no information" answer.
"""
from __future__ import annotations

import re

from app.engine.query import Evidence, Hop, QueryPlan
from app.engine.timeutil import TimeKey, to_iso, to_key
from app.engine.timeutil import key as tkey


class UnsupportedQuestion(ValueError):
    pass


_ENT = r"(?:the\s+)?(?P<e>[A-Za-z0-9][\w .&-]*?)"
_WHEN = r"(?:\s+(?:on|at|as of|in)\s+(?P<when>\d{4}(?:-\d{2}-\d{2})?))?"
_NOW = r"(?:\s+(?:now|today|currently))?"


def _when(s: str | None, t_q: TimeKey) -> TimeKey:
    """A full ISO date is used as-is; a bare year means mid-year (July 1) of that year."""
    if not s:
        return t_q
    if len(s) == 4:
        return tkey(int(s), 7, 1)
    return to_key(s)


PATTERNS: list[tuple[str, str]] = [
    ("current", rf"^who\s+is\s+{_ENT}'s\s+ceo{_NOW}$"),
    ("current", rf"^who\s+is\s+(?:the\s+)?ceo\s+of\s+{_ENT}{_NOW}$"),
    ("asof", rf"^who\s+was\s+{_ENT}'s\s+ceo{_WHEN}$"),
    ("asof", rf"^who\s+was\s+(?:the\s+)?ceo\s+of\s+{_ENT}{_WHEN}$"),
    ("multihop", rf"^where\s+did\s+{_ENT}'s\s+(?:(?P<year>\d{{4}})\s+)?ceo\s+work\s+before\s+joining{_WHEN}$"),
    ("multihop", rf"^where\s+did\s+(?:the\s+)?(?:(?P<year>\d{{4}})\s+)?ceo\s+of\s+{_ENT}"
                 rf"\s+work\s+before\s+joining{_WHEN}$"),
    ("board", rf"^who\s+(?:sits|sat|is|are)\s+on\s+{_ENT}'s\s+board{_NOW}{_WHEN}$"),
    ("board", rf"^who\s+(?:sits|sat|is|are)\s+on\s+the\s+board\s+of\s+{_ENT}{_NOW}{_WHEN}$"),
    ("hq", rf"^where\s+is\s+{_ENT}\s+headquartered{_NOW}{_WHEN}$"),
    ("hq", rf"^what\s+is\s+{_ENT}'s\s+(?:hq|headquarters){_NOW}{_WHEN}$"),
    ("revenue", rf"^what\s+(?:was|is)\s+{_ENT}'s\s+(?P<year>\d{{4}})\s+revenue$"),
    ("revenue", rf"^what\s+(?:was|is)\s+{_ENT}'s\s+revenue\s+(?:in|for)\s+(?P<year>\d{{4}})$"),
]


def offline_plan(question: str, t_q: TimeKey) -> QueryPlan:
    q = question.strip().rstrip("?").strip()
    q = re.sub(r"\s+", " ", q).replace("’", "'")
    for qtype, pat in PATTERNS:
        m = re.match(pat, q, flags=re.IGNORECASE)
        if not m:
            continue
        g = m.groupdict()
        ent = g["e"].strip()
        when = g.get("when")
        if qtype == "revenue":
            return QueryPlan(ent, t_q, [Hop("REVENUE", period=int(g["year"]))], qtype="revenue")
        if qtype == "multihop":
            t = _when(g.get("year") or when, t_q)
            return QueryPlan(ent, t, [Hop("CEO_OF"), Hop("EMPLOYED_BY", time_fn="before_start")], qtype="multihop")
        rel = {"current": "CEO_OF", "asof": "CEO_OF", "board": "BOARD_MEMBER", "hq": "HQ_IN"}[qtype]
        return QueryPlan(ent, _when(when, t_q), [Hop(rel)], qtype=qtype)
    raise UnsupportedQuestion("unsupported question in offline mode")


def _cite(ev: Evidence) -> str:
    parts = []
    for e in ev.edges:
        srcs = ", ".join(e.sources)
        parts.append(f"{e.o}: {srcs}; valid from {to_iso(e.valid_from)}; belief {e.belief:.2f}; {e.state}")
    return " [" + " | ".join(parts) + "]" if parts else ""


def offline_write(question: str, ev: Evidence) -> str:
    p = ev.plan
    when = to_iso(p.t_q)
    if ev.no_information:
        hop = ev.hops[-1] if ev.hops else None
        what = f"{hop.entity} {hop.relation}" if hop else p.anchor_entity
        return f"No information: the graph has no valid {what} fact as of {to_iso(hop.t if hop else p.t_q)}."
    vals = ", ".join(ev.values)
    if p.qtype in ("current", "asof"):
        text = f"{p.anchor_entity}'s CEO as of {when} is {vals}."
    elif p.qtype == "multihop":
        ceo = ev.hops[0].chosen[0] if ev.hops and ev.hops[0].chosen else None
        t2 = to_iso(ev.hops[1].t) if len(ev.hops) > 1 else when
        text = (f"{ceo.o if ceo else '?'} (CEO of {p.anchor_entity} as of {when}, since "
                f"{to_iso(ceo.valid_from) if ceo else '?'}) worked at {vals} before joining (as of {t2}).")
    elif p.qtype == "board":
        text = f"{p.anchor_entity}'s board as of {when}: {vals}."
    elif p.qtype == "hq":
        text = f"{p.anchor_entity} is headquartered in {vals} (as of {when})."
    elif p.qtype == "revenue":
        text = f"{p.anchor_entity}'s revenue for {p.hops[0].period} is {vals}."
    else:
        text = f"Answer: {vals}."
    text += _cite(ev)
    contested = [e for h in ev.hops for e in h.contested]
    if contested:
        text += " Contested values: " + "; ".join(
            f"{e.o} (belief {e.belief:.2f}, sources {', '.join(e.sources)})" for e in contested) + "."
    if ev.branches:
        alts = "; ".join(", ".join(b) for b in ev.branches)
        text += f" Alternative answers if a contested value is true: {alts}."
    return text
