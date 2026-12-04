"""CLAUDE.md rule 1: the engine is pure Python — no Neo4j, graphiti-core, FastAPI or LLM clients."""
from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN = ("neo4j", "graphiti_core", "fastapi", "starlette", "openai", "anthropic", "google", "httpx",
             "requests", "app.graph", "app.api", "app.services")


def test_engine_imports_are_pure():
    for path in (Path(__file__).parents[1] / "app" / "engine").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert not n.startswith(FORBIDDEN), f"{path.name} imports {n}"
