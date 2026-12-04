"""Neo4jStore: the engine's Store protocol backed by Neo4j (SPEC §10.2, live mode).

The engine relies on object identity inside one key's revision (``e is new``) and mutates edges
in place. So a transaction loads each key's edges once into an identity map, the engine works on
those Python objects, and commit writes every touched key back in the *same* Neo4j write
transaction. Outside a transaction (queries, timelines) reads go straight to the database.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.engine.types import ChangeType, Edge, EdgeKey, EdgeState, Source

SCHEMA = Path(__file__).parent / "cypher" / "schema.cypher"

_FACT_RETURN = "s.name AS s, o.name AS o, properties(f) AS f"  # .data() turns relationships into tuples

# Entities are matched by uuid (resolved in Python, see _entity_uuids) so a name that Graphiti
# stored twice never produces two FACT relationships.
_UPSERT_FACT = """
UNWIND $rows AS row
MATCH (s {uuid: row.su}) MATCH (o {uuid: row.ou})
MERGE (s)-[f:FACT {id: row.id}]->(o)
SET f += row.props, f.group_id = $g
"""
_FIND_ENTITIES = """
UNWIND $names AS nm
OPTIONAL MATCH (n {name: nm, group_id: $g}) WHERE n:Entity OR n:ChronoEntity
WITH nm, n ORDER BY n.created_at
RETURN nm, collect(n.uuid)[0] AS u
"""
# Nodes ChronoGraph has to create itself get their own label: Graphiti's searches expect embeddings on :Entity.
_CREATE_ENTITIES = """
UNWIND $names AS nm
CREATE (n:ChronoEntity {name: nm, group_id: $g, uuid: randomUUID(), created_at: datetime()})
RETURN nm, n.uuid AS u
"""


def edge_props(e: Edge, key: EdgeKey) -> dict[str, Any]:
    return {
        "name": e.p, "key_json": json.dumps(list(key)), "valid_at": e.valid_from, "invalid_at": e.invalid_at,
        "period": e.period, "state": str(e.state), "belief": e.belief, "created_at": e.created,
        "expired_at": e.expired_at.isoformat() if e.expired_at else None,
        "change_type": str(e.change_type) if e.change_type else None, "corrected_by": e.corrected_by,
        "refined_by": e.refined_by, "sources_json": json.dumps(e.sources), "episode_ids": list(e.episode_ids),
    }


def edge_from_record(s: str, o: str, f: dict[str, Any]) -> Edge:
    from datetime import datetime

    return Edge(
        id=f["id"], s=s, p=f["name"], o=o, valid_from=int(f["valid_at"]), period=f.get("period"),
        invalid_at=f.get("invalid_at"), state=EdgeState(f["state"]), sources=json.loads(f.get("sources_json") or "{}"),
        belief=float(f.get("belief", 1.0)), created=int(f.get("created_at", 0)),
        expired_at=datetime.fromisoformat(f["expired_at"]) if f.get("expired_at") else None,
        change_type=ChangeType(f["change_type"]) if f.get("change_type") else None,
        corrected_by=f.get("corrected_by"), refined_by=f.get("refined_by"),
        episode_ids=list(f.get("episode_ids") or []),
    )


def _source(x: dict[str, Any]) -> Source:
    return Source(x["id"], x["type"], float(x["prior"]), int(x.get("agree") or 0), int(x.get("disagree") or 0),
                  x.get("name"))


class Neo4jStore:
    """All ChronoGraph data lives under one ``group_id`` so a workspace reset can drop it cleanly."""

    def __init__(self, driver: Any, group_id: str = "chronograph", database: str | None = None) -> None:
        self.driver = driver
        self.group_id = group_id
        self.database = database
        self._tx: Any = None  # open neo4j transaction, if any
        self._session: Any = None
        self._cache: dict[EdgeKey, list[Edge]] = {}
        self._dirty_sources: dict[str, Source] = {}
        self._uuids: dict[str, str] = {}

    # ------------------------------------------------------------------ plumbing
    def _run(self, query: str, **params: Any) -> list[dict[str, Any]]:
        if self._tx is not None:
            return [r.data() for r in self._tx.run(query, **params)]
        recs, _, _ = self.driver.execute_query(query, parameters_=params, database_=self.database)
        return [r.data() for r in recs]

    def apply_schema(self) -> list[str]:
        """Run schema.cypher; returns warnings for statements an existing index already covers.

        Comment lines are removed *before* splitting on ';' (a comment may contain one).
        """
        text = "\n".join(ln for ln in SCHEMA.read_text(encoding="utf-8").splitlines()
                         if not ln.strip().startswith("//"))
        warnings = []
        for stmt in text.split(";"):
            body = stmt.strip()
            if body:
                try:
                    self._run(body)
                except Exception as exc:  # noqa: BLE001 - e.g. an equivalent index created by Graphiti
                    warnings.append(f"{body.split(' IF')[0]}: {exc}")
        return warnings

    def clear(self) -> None:
        """Delete this group's ChronoGraph facts, sources and rules (Graphiti's own nodes stay)."""
        self._run("MATCH ()-[f:FACT {group_id: $g}]->() DELETE f", g=self.group_id)
        self._run("MATCH (s:Source {group_id: $g}) DETACH DELETE s", g=self.group_id)
        self._run("MATCH (r:CardinalityRule {group_id: $g}) DETACH DELETE r", g=self.group_id)
        self._run("MATCH (n:ChronoEntity {group_id: $g}) WHERE NOT (n)--() DELETE n", g=self.group_id)
        self._uuids.clear()

    # ------------------------------------------------------------------ transactions
    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self._tx is not None:  # nested: join the outer transaction
            yield
            return
        self._session = self.driver.session(database=self.database)
        self._tx = self._session.begin_transaction()
        try:
            yield
            self._flush()
            self._tx.commit()
        except BaseException:
            self._tx.rollback()
            raise
        finally:
            self._tx = None
            self._session.close()
            self._session = None
            self._cache.clear()
            self._dirty_sources.clear()

    def _flush(self) -> None:
        for key, edges in self._cache.items():
            self._write(edges, key)
        for s in self._dirty_sources.values():
            self._write_source(s)

    def _entity_uuids(self, names: set[str]) -> dict[str, str]:
        todo = sorted(n for n in names if n not in self._uuids)
        if todo:
            found = {r["nm"]: r["u"] for r in self._run(_FIND_ENTITIES, names=todo, g=self.group_id)}
            missing = [n for n in todo if not found.get(n)]
            if missing:
                found.update({r["nm"]: r["u"] for r in self._run(_CREATE_ENTITIES, names=missing, g=self.group_id)})
            self._uuids.update({k: v for k, v in found.items() if v})
        return self._uuids

    def _write(self, edges: list[Edge], key: EdgeKey) -> None:
        if edges:
            u = self._entity_uuids({e.s for e in edges} | {e.o for e in edges})
            rows = [{"su": u[e.s], "ou": u[e.o], "id": e.id, "props": edge_props(e, key)} for e in edges]
            self._run(_UPSERT_FACT, rows=rows, g=self.group_id)

    # ------------------------------------------------------------------ edges
    def _load(self, key: EdgeKey) -> list[Edge]:
        recs = self._run(
            f"MATCH (s)-[f:FACT {{key_json: $k, group_id: $g}}]->(o) RETURN {_FACT_RETURN} "
            "ORDER BY f.created_at, f.id", g=self.group_id, k=json.dumps(list(key)))
        return [edge_from_record(r["s"], r["o"], r["f"]) for r in recs]

    def get_edges(self, key: EdgeKey) -> list[Edge]:
        if self._tx is None:
            return self._load(key)
        if key not in self._cache:
            self._cache[key] = self._load(key)
        return self._cache[key]

    def put_edge(self, e: Edge, key: EdgeKey) -> None:
        if self._tx is not None:
            self.get_edges(key).append(e)
        else:
            self._write([e], key)

    def update_edges(self, edges: list[Edge]) -> None:
        if self._tx is None:
            for e in edges:
                k = self._run("MATCH ()-[f:FACT {id: $id, group_id: $g}]->() RETURN f.key_json AS k",
                              id=e.id, g=self.group_id)
                self._write([e], tuple(json.loads(k[0]["k"])) if k else (e.s, e.p))
        # inside a transaction, the identity map is flushed on commit

    def _query_edges(self, where: str, **params: Any) -> list[Edge]:
        recs = self._run(f"MATCH (s)-[f:FACT {{group_id: $g}}]->(o) WHERE {where} "
                         f"RETURN {_FACT_RETURN} ORDER BY f.created_at, f.id", g=self.group_id, **params)
        return [edge_from_record(r["s"], r["o"], r["f"]) for r in recs]

    def edges_for_subject(self, s: str) -> list[Edge]:
        return self._query_edges("s.name = $s", s=s)

    def edges_for_object(self, o: str, p: str | None = None) -> list[Edge]:
        return self._query_edges("o.name = $o AND ($p IS NULL OR f.name = $p)", o=o, p=p)

    def all_edges(self) -> list[Edge]:
        return self._query_edges("true")

    def keys(self) -> list[EdgeKey]:
        recs = self._run("MATCH ()-[f:FACT {group_id: $g}]->() RETURN DISTINCT f.key_json AS k", g=self.group_id)
        return [tuple(json.loads(r["k"])) for r in recs]

    def subjects(self) -> list[str]:
        recs = self._run("MATCH (s)-[:FACT {group_id: $g}]->() RETURN DISTINCT s.name AS s", g=self.group_id)
        return [r["s"] for r in recs]

    def max_created(self) -> int:
        recs = self._run("MATCH ()-[f:FACT {group_id: $g}]->() RETURN max(f.created_at) AS m", g=self.group_id)
        return int(recs[0]["m"] or 0) if recs else 0

    # ------------------------------------------------------------------ sources
    def _write_source(self, s: Source) -> None:
        self._run("MERGE (x:Source {id: $id}) SET x.group_id = $g, x.type = $type, x.prior = $prior, "
                  "x.agree = $agree, x.disagree = $disagree, x.name = $name",
                  id=s.id, g=self.group_id, type=s.type, prior=s.prior, agree=s.agree, disagree=s.disagree, name=s.name)

    def get_source(self, id: str) -> Source | None:
        if id in self._dirty_sources:
            return self._dirty_sources[id]
        recs = self._run("MATCH (x:Source {id: $id, group_id: $g}) RETURN x", id=id, g=self.group_id)
        if not recs:
            return None
        x = recs[0]["x"]
        src = _source(x)
        if self._tx is not None:  # identity within a transaction: trust votes mutate this object
            self._dirty_sources[id] = src
        return src

    def put_source(self, s: Source) -> None:
        if self._tx is not None:
            self._dirty_sources[s.id] = s
        else:
            self._write_source(s)

    def all_sources(self) -> list[Source]:
        recs = self._run("MATCH (x:Source {group_id: $g}) RETURN x ORDER BY x.id", g=self.group_id)
        out = [_source(r["x"]) for r in recs]
        return [self._dirty_sources.get(s.id, s) for s in out]

    # ------------------------------------------------------------------ cardinality rules
    def put_rule(self, relation: str, card: str, origin: str) -> None:
        self._run("MERGE (r:CardinalityRule {relation: $r}) SET r.type = $t, r.origin = $o, r.group_id = $g",
                  r=relation, t=card, o=origin, g=self.group_id)

    def rules(self) -> list[tuple[str, str, str]]:
        recs = self._run("MATCH (r:CardinalityRule {group_id: $g}) RETURN r.relation AS r, r.type AS t, r.origin AS o",
                         g=self.group_id)
        return [(r["r"], r["t"], r["o"]) for r in recs]
