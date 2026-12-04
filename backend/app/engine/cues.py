"""Cue lexicon (SPEC §10.4) and hedge-word confidence for text extracted in live mode.

Pure functions: the Graphiti adapter calls them on each extracted fact plus its episode text.
"""
from __future__ import annotations

import re

from app.engine.types import Cue

UPDATE_CUES = ("appointed", "named", "succeeded", "replaced", "took over", "became", "joins as", "steps down",
               "stepped down", "moved headquarters", "relocated")
CORRECTION_CUES = ("restated", "erratum", "correction", "corrected", "misstated", "revised figure", "clarification")
REFINE_CUES = ("more precisely", "specifically", "located at")
HEDGES = ("rumour", "rumor", "reportedly", "allegedly", "unconfirmed", "might", "could be", "sources say",
          "it is said", "speculation", "speculated", "possibly")


def _has(text: str, cues: tuple[str, ...]) -> str | None:
    t = " " + re.sub(r"\s+", " ", text.lower()) + " "
    for c in cues:
        if re.search(r"\b" + re.escape(c.strip()) + r"\b", t):
            return c
    return None


def detect_cue(fact: str, context: str = "") -> tuple[Cue, str | None]:
    """Correction beats refine beats update; the fact sentence is checked before the whole episode.

    Corrections are rare and explicit, so they win; an update cue in the surrounding text must not
    turn a correction into an update.
    """
    for text in (fact, context):
        for cue, words in ((Cue.CORRECTION, CORRECTION_CUES), (Cue.REFINE, REFINE_CUES), (Cue.UPDATE, UPDATE_CUES)):
            hit = _has(text, words)
            if hit:
                return cue, hit
    return Cue.NONE, None


def hedge_confidence(text: str) -> float:
    """1.0 for plain statements, 0.6 when the sentence hedges (rumour, reportedly, …)."""
    return 0.6 if _has(text, HEDGES) else 1.0


_YEAR = re.compile(r"\b(?:FY\s?)?((?:19|20)\d{2})\b", re.IGNORECASE)


def year_in(text: str) -> int | None:
    m = _YEAR.search(text)
    return int(m.group(1)) if m else None
