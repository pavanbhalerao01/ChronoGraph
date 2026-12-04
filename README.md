# ChronoGraph

Temporal GraphRAG revision engine (F1–F5) on top of graphiti-core and Neo4j, with a React UI
that shows every decision live. Full specification: [docs/SPEC.md](docs/SPEC.md).

> Work in progress — full setup instructions are written in Phase 8.

## Quick start (offline mode)
```bash
cd backend && uv sync && uv run python -m uvicorn app.main:app --reload --port 8000
cd frontend && npm install && npm run dev      # http://localhost:5173
```
