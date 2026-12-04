"""Hand-written Acme demo scenario (SPEC §12.2): small, readable, one example of every rule.

The story is fiction. ``DEMO_TRUTH`` is the story's own ground truth, used only to show
correct/wrong chips next to each system's answer in the UI.
"""
from __future__ import annotations

from app.engine.timeutil import to_key
from app.engine.types import Claim, Source

DEMO_SOURCES = [
    Source("official_0", "official", 0.9, name="Acme Annual Report"),
    Source("official_1", "official", 0.9, name="Acme Press Office"),
    Source("news_0", "news", 0.7, name="Metro Business Daily"),
    Source("news_1", "news", 0.7, name="Tech Ledger"),
    Source("forum_0", "forum", 0.4, name="InvestorChat forum"),
]

# (doc_date, source, s, p, o, valid_from, cue, period) in publication order
_ROWS = [
    ("2018-03-01", "news_0", "Rahul Mehta", "EMPLOYED_BY", "Zenith Labs", "2018-03-01", "none", None),
    ("2022-04-30", "official_0", "Acme", "HQ_IN", "Pune", "2016-01-01", "none", None),
    ("2022-04-30", "official_0", "Acme", "BOARD_MEMBER", "Asha Rao", "2020-01-01", "none", None),
    ("2022-04-30", "official_0", "Acme", "BOARD_MEMBER", "Bilal Khan", "2020-01-01", "none", None),
    ("2022-04-30", "official_0", "Acme", "BOARD_MEMBER", "Chen Li", "2020-01-01", "none", None),
    ("2023-01-10", "official_1", "Acme", "CEO_OF", "Rahul Mehta", "2023-01-10", "update", None),
    ("2023-01-10", "official_1", "Rahul Mehta", "EMPLOYED_BY", "Acme", "2023-01-10", "update", None),
    ("2023-01-12", "news_0", "Acme", "CEO_OF", "Rahul Mehta", "2023-01-10", "update", None),
    ("2023-04-30", "official_0", "Acme", "CEO_OF", "Rahul Mehta", "2023-01-10", "none", None),
    ("2024-02-01", "news_1", "Acme", "HQ_IN", "Tech Park, Pune", "2016-01-01", "refine", None),
    ("2024-03-15", "official_0", "Acme", "REVENUE", "11 Cr", "2023-01-01", "none", 2023),
    ("2025-03-15", "official_0", "Acme", "REVENUE", "14 Cr", "2024-01-01", "none", 2024),
    ("2025-06-01", "official_1", "Acme", "BOARD_MEMBER", "Divya Nair", "2025-06-01", "update", None),
    ("2025-09-20", "official_0", "Acme", "REVENUE", "12 Cr", "2024-01-01", "correction", 2024),
    ("2026-09-01", "forum_0", "Acme", "CEO_OF", "Vikram Das", "2026-09-01", "none", None),
]

DEMO_QUESTIONS = [
    "Who is Acme's CEO now?",
    "What was Acme's 2024 revenue?",
    "Where did Acme's 2025 CEO work before joining?",
    "Who sits on Acme's board?",
]

# (qtype, entity, period) -> correct values, per the story above
DEMO_TRUTH: dict[tuple, list[str]] = {
    ("current", "Acme", None): ["Rahul Mehta"],
    ("revenue", "Acme", 2024): ["12 Cr"],
    ("revenue", "Acme", 2023): ["11 Cr"],
    ("multihop", "Acme", None): ["Zenith Labs"],
    ("board", "Acme", None): ["Asha Rao", "Bilal Khan", "Chen Li", "Divya Nair"],
    ("hq", "Acme", None): ["Tech Park, Pune"],
}


def demo_claims() -> list[Claim]:
    out = []
    for i, (doc, src, s, p, o, vf, cue, period) in enumerate(_ROWS, start=1):
        out.append(Claim(s, p, o, to_key(vf), period, cue, src, to_key(doc), episode_id=f"demo_{i:02d}"))
    return out
