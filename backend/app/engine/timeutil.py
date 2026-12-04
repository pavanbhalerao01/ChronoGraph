"""Internal time keys.

The engine orders time with integer keys of the form ``yyyymmdd`` (e.g. 2023-01-10 -> 20230110).
Why not ``datetime.date``: the reference prototype does arithmetic directly on these ints
(``-1`` = "just before", ``+5000`` for the classifier fallback gap, ``+lag`` days on doc dates), and
SPEC §12.1 requires bit-identical results on its seeds. Keys produced by that arithmetic are not
always real calendar dates (``20230100``), but they keep the ordering the rules need. Real dates
enter and leave the engine only through :func:`to_key` / :func:`to_iso`.
"""
from __future__ import annotations

import calendar
from datetime import date

TimeKey = int

# "+infinity" used when SERIES relations are read regardless of time (prototype: 10**9).
T_INF: TimeKey = 10**9


def to_key(d: date | str) -> TimeKey:
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    return d.year * 10000 + d.month * 100 + d.day


def key(y: int, m: int = 1, day: int = 1) -> TimeKey:
    """Prototype's ``d(y, m, day)``."""
    return y * 10000 + m * 100 + day


def prev(t: TimeKey) -> TimeKey:
    """The instant just before ``t`` (prototype: ``t - 1``). Order-correct even if not a real date."""
    return t - 1


def to_date(t: TimeKey) -> date:
    """Best-effort conversion of a key to a real date (for display only).

    Out-of-range months/days produced by prototype arithmetic are normalised by clamping, so
    ``20230100`` -> 2022-12-31 and ``20160161`` -> 2016-01-31.
    """
    y, rest = divmod(int(t), 10000)
    m, dd = divmod(rest, 100)
    if m < 1:
        y, m, dd = y - 1, 12, 31
    if m > 12:
        m, dd = 12, 31
    if dd < 1:
        if m == 1:
            y, m = y - 1, 12
        else:
            m -= 1
        dd = calendar.monthrange(y, m)[1]
    return date(y, m, min(dd, calendar.monthrange(y, m)[1]))


def to_iso(t: TimeKey | None) -> str | None:
    if t is None:
        return None
    if t >= T_INF:
        return "9999-12-31"
    return to_date(t).isoformat()
