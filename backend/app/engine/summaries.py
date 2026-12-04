"""F5 — revision-triggered summary refresh (SPEC §9).

Summaries are cached text over facts. Regenerating all of them after every batch is wasteful;
only scopes whose covered facts changed (new edge or state change) are marked dirty and
regenerated. Counters let the Results page compare dirty-only refresh with a full rebuild.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.engine.timeutil import TimeKey
from app.engine.types import Edge

# (entity, year | None) -> text and covered edge ids
SummaryFn = Callable[[str, int | None], tuple[str, set[str]]]


@dataclass
class SummaryVersion:
    id: str
    scope: str  # "C00" or "C00@2024"
    entity: str
    year: int | None
    text: str
    valid_from: int  # refresh round when this version became current
    invalid_at: int | None = None
    covers: set[str] = field(default_factory=set)
    dirty: bool = False


def scope_id(entity: str, year: int | None) -> str:
    return entity if year is None else f"{entity}@{year}"


class SummaryManager:
    def __init__(self) -> None:
        self.versions: dict[str, list[SummaryVersion]] = {}
        self.dirty_scopes: set[str] = set()
        self.dirty_entities: set[str] = set()
        self.by_entity: dict[str, set[str]] = {}
        self.rounds = 0
        self.dirty_refreshes = 0
        self.full_rebuild_equivalent = 0
        self._n = 0

    def _year_scopes(self, e: Edge) -> list[str]:
        """Year scopes touched by an edge: every existing year scope inside its interval."""
        out = []
        for sid in self.by_entity.get(e.s, ()):
            v = self.versions[sid][-1]
            if v.year is None:
                continue
            lo, hi = v.year * 10000, (v.year + 1) * 10000
            if e.valid_from < hi and (e.invalid_at is None or e.invalid_at > lo) or e.id in v.covers:
                out.append(sid)
        return out

    def mark(self, e: Edge) -> list[str]:
        """Mark summaries covering this edge's subject dirty; returns the scopes marked."""
        scopes = [scope_id(e.s, None), *self._year_scopes(e)]
        self.dirty_entities.add(e.s)
        for sid in scopes:
            self.dirty_scopes.add(sid)
            if sid in self.versions:
                self.versions[sid][-1].dirty = True
        return scopes

    def ensure_scopes(self, entity: str, years: list[int]) -> None:
        for sid in [scope_id(entity, None)] + [scope_id(entity, y) for y in years]:
            if sid not in self.versions:
                self.dirty_scopes.add(sid)

    def all_scopes(self) -> set[str]:
        return set(self.versions) | self.dirty_scopes

    def refresh(self, make: SummaryFn) -> list[SummaryVersion]:
        """Regenerate only dirty scopes. Closes the old version and opens a new one."""
        self.rounds += 1
        self.full_rebuild_equivalent += len(self.all_scopes())
        out = []
        for sid in sorted(self.dirty_scopes):
            entity, _, y = sid.partition("@")
            year = int(y) if y else None
            text, covers = make(entity, year)
            vers = self.versions.setdefault(sid, [])
            self.by_entity.setdefault(entity, set()).add(sid)
            if vers:
                vers[-1].invalid_at = self.rounds
                vers[-1].dirty = False
            self._n += 1
            v = SummaryVersion(f"sum_{self._n}", sid, entity, year, text, self.rounds, covers=covers)
            vers.append(v)
            out.append(v)
        self.dirty_refreshes += len(out)
        self.dirty_scopes.clear()
        self.dirty_entities.clear()
        return out

    def for_entity(self, entity: str) -> list[SummaryVersion]:
        return [v for sid in sorted(self.by_entity.get(entity, ())) for v in self.versions[sid]]


def year_of(t: TimeKey) -> int:
    return int(t) // 10000
