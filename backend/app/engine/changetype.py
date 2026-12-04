"""F3 — change-type semantics (SPEC §5).

A clash between a new edge and live edges under the same key is not always a contradiction:
it can be an update (the world changed), a correction (the record was wrong), a refinement
(more specific value) or a genuine dispute. Each type has a different effect on the timeline.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.engine.llm_port import LLMPort
from app.engine.types import Cardinality, ChangeType, Claim, Cue, Edge, EdgeState


@dataclass
class Classification:
    type: ChangeType
    decided_by: str  # rule:ablation | rule:cue | rule:self_correction | rule:same_date | rule:suffix | llm
    rationale: str
    llm_call: bool = False


def classify(c: Claim, new: Edge, live: list[Edge], *, f3: bool, llm: LLMPort,
             r: Callable[[str], float], gap: int, min_trust: float) -> Classification:
    """Rules in the prototype's ``_classify`` order. Only the last rule calls the LLM."""
    if not f3:
        return Classification(ChangeType.DISPUTE, "rule:ablation", "F3 disabled: every clash is a dispute")
    cue = str(c.cue)
    if cue in (Cue.CORRECTION, Cue.REFINE):
        return Classification(ChangeType(cue), "rule:cue", f'text cue "{cue}"')
    if any(c.source in e.sources and e.valid_from == new.valid_from for e in live):
        return Classification(ChangeType.CORRECTION, "rule:self_correction",
                              f"{c.source} restates its own claim for the same start date")
    if cue == Cue.UPDATE:
        same = [e for e in live if e.valid_from == new.valid_from]
        if same:
            return Classification(ChangeType.DISPUTE, "rule:same_date",
                                  f'"update" cue but {same[0].o} starts on the same date')
        return Classification(ChangeType.UPDATE, "rule:cue", 'text cue "update" with a new start date')
    if any(c.o.endswith(", " + e.o) for e in live):
        return Classification(ChangeType.REFINE, "rule:suffix", "new value is a more specific form of the old one")
    v = llm.classify_change(c, new, live, r(c.source), gap, min_trust)
    return Classification(v.type, v.decided_by, v.rationale, llm_call=True)


def apply_update(new: Edge, live: list[Edge], all_edges: list[Edge]) -> list[Edge]:
    """Close live edges that started earlier; close a late-arriving new edge at the next start."""
    changed = []
    for e in live:
        if e.valid_from < new.valid_from and (e.invalid_at is None or e.invalid_at > new.valid_from):
            e.invalid_at = new.valid_from
            e.state = EdgeState.SUPERSEDED
            e.change_type = ChangeType.UPDATE
            changed.append(e)
    later = [e.valid_from for e in all_edges
             if e is not new and e.valid_from > new.valid_from and e.state != EdgeState.REJECTED]
    if later:
        new.invalid_at = min(later)
    return changed


def apply_correction(c: Claim, new: Edge, live: list[Edge], card: Cardinality,
                     penalise: Callable[[str], None], exempt_self: bool = True) -> list[Edge]:
    """Retract the corrected edges and penalise their sources — except the issuer itself."""
    changed = []
    for e in live:
        if e.valid_from == new.valid_from or card == Cardinality.SERIES:
            e.state = EdgeState.RETRACTED
            e.change_type = ChangeType.CORRECTION
            e.corrected_by = new.id
            changed.append(e)
            for s in e.sources:
                if s != c.source or not exempt_self:
                    penalise(s)
    return changed


def apply_refine(c: Claim, new: Edge, live: list[Edge]) -> list[Edge]:
    changed = []
    for e in live:
        if c.o.endswith(e.o):
            e.state = EdgeState.REFINED
            e.invalid_at = None
            e.change_type = ChangeType.REFINE
            e.refined_by = new.id
            changed.append(e)
    return changed
