"""Store protocol + in-memory implementation (SPEC §10.1).

Edge lists are kept in insertion order per key: the rules break ties with ``max()`` over that
order exactly as the prototype does, so ordering is part of the contract.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol

from app.engine.types import Edge, EdgeKey, Source


class Store(Protocol):
    def get_edges(self, key: EdgeKey) -> list[Edge]: ...
    def put_edge(self, e: Edge, key: EdgeKey) -> None: ...
    def update_edges(self, edges: list[Edge]) -> None: ...
    def get_source(self, id: str) -> Source | None: ...
    def put_source(self, s: Source) -> None: ...
    def all_sources(self) -> list[Source]: ...
    def edges_for_subject(self, s: str) -> list[Edge]: ...
    def edges_for_object(self, o: str, p: str | None = None) -> list[Edge]: ...
    def all_edges(self) -> list[Edge]: ...
    def keys(self) -> list[EdgeKey]: ...
    def transaction(self): ...  # context manager


class InMemoryStore:
    """Dict-backed store. Returned edge lists are the live lists, so updates are in place."""

    def __init__(self) -> None:
        self._edges: dict[EdgeKey, list[Edge]] = defaultdict(list)
        self._by_subject: dict[str, list[EdgeKey]] = defaultdict(list)
        self._sources: dict[str, Source] = {}

    def get_edges(self, key: EdgeKey) -> list[Edge]:
        return self._edges[key] if key in self._edges else []

    def put_edge(self, e: Edge, key: EdgeKey) -> None:
        """``key`` is passed explicitly: it depends on cardinality and ablation flags, not just the edge."""
        if key not in self._edges:
            self._by_subject[e.s].append(key)
        self._edges[key].append(e)

    def update_edges(self, edges: list[Edge]) -> None:
        pass  # objects are shared; nothing to write back

    def get_source(self, id: str) -> Source | None:
        return self._sources.get(id)

    def put_source(self, s: Source) -> None:
        self._sources[s.id] = s

    def all_sources(self) -> list[Source]:
        return list(self._sources.values())

    def edges_for_subject(self, s: str) -> list[Edge]:
        return [e for k in self._by_subject.get(s, []) for e in self._edges[k]]

    def edges_for_object(self, o: str, p: str | None = None) -> list[Edge]:
        return [e for lst in self._edges.values() for e in lst if e.o == o and (p is None or e.p == p)]

    def all_edges(self) -> list[Edge]:
        return [e for lst in self._edges.values() for e in lst]

    def keys(self) -> list[EdgeKey]:
        return list(self._edges.keys())

    def subjects(self) -> list[str]:
        return list(self._by_subject.keys())

    @contextmanager
    def transaction(self) -> Iterator[None]:
        yield
