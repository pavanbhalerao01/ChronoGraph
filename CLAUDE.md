# ChronoGraph — project memory for Claude Code

Read this file at the start of every session. The full specification is in `docs/SPEC.md`;
the build plan and phase prompts are in `docs/PROMPTS.md`. Read both before writing code.

## What this project is
ChronoGraph is a temporal GraphRAG system. It sits on top of **graphiti-core** (Zep's
bi-temporal knowledge-graph engine) and **Neo4j**, and replaces Graphiti's
"newest claim always wins" conflict rule with five features:

- **F1 Cardinality gate**: relation types functional / multi-valued / time-series / immutable decide which facts can compete.
- **F2 Evidence-weighted belief + learned source trust**: disputes are settled by support from reliable sources.
- **F3 Change-type semantics**: every conflict is an update, correction, refinement or dispute, and each has a different effect on the timeline.
- **F4 Per-hop temporal assembly**: each hop of a multi-hop question is evaluated at its own time.
- **F5 Revision-triggered summary refresh**: only summaries covering revised facts are regenerated.

A React frontend shows every decision live (trace), a timeline view, and a side-by-side
comparison with two baselines (Graphiti-style newest-wins, latest-document vector RAG).

## Non-negotiable rules
1. **The rule engine is pure Python and deterministic.** `backend/app/engine/` must not import
   Neo4j, graphiti-core, FastAPI or any LLM client. LLM calls go through an interface
   (`LLMPort`) that has a deterministic offline implementation. All engine logic must be unit-testable without network or database.
2. **Offline/demo mode must always work** (`CHRONO_MODE=offline`): no API key, no Neo4j,
   in-memory store, structured claims from the synthetic generator. The whole UI must be demoable in this mode.
3. **Never fabricate numbers.** Every number shown in the UI or written to a results file
   must come from code that actually ran. No hard-coded "example" accuracies.
4. The reference prototype `reference/chronograph_proto.py` is the ground truth for engine
   behaviour. The ported engine must reproduce its numbers exactly on the same seeds
   (see SPEC §11 acceptance tests). Do not "improve" the rules silently; if you change a rule,
   say so and update the regression expectations deliberately.
5. Keep every decision traceable: each state change emits a `TraceEvent` (SPEC §8).
6. Work phase by phase (docs/PROMPTS.md). Finish a phase, run its tests, show me the result, then stop and wait.

## Tech stack (do not change without asking)
- Backend: Python 3.11, FastAPI, Pydantic v2, uvicorn, pytest, ruff. Dependency management with `uv` (fallback: pip + requirements.txt).
- Graph: Neo4j 5.26 in Docker (docker-compose), graphiti-core (latest), official `neo4j` Python driver.
- LLM: provider-agnostic via graphiti-core clients; default OpenAI, must also work with Gemini and an OpenAI-compatible local server (Ollama). Configured by env vars.
- Frontend: React 18 + Vite + TypeScript + Tailwind CSS, React Flow (graph/timeline), Recharts (charts), Server-Sent Events for live trace.
- Fonts/colours: see SPEC §9.6.

## Commands (keep these working; update this section if they change)
- `.\start.ps1` (or `-Offline` / `-LiveDemo`): one-command launcher (Neo4j if live, backend, frontend, browser)
- `docker compose up -d neo4j` — start Neo4j (browser on http://localhost:7474)
- `cd backend && uv sync && uv run python -m uvicorn app.main:app --reload --port 8000`
- `cd backend && uv run python -m pytest -q`
  (`python -m …` form is used because Windows Application Control on the dev machine blocks the
  generated `uvicorn.exe`/`pytest.exe` shims. If `uv sync` creates a blocked venv, create it with
  `python3.11 -m venv backend/.venv` first; uv then reuses it.)
- `cd backend && uv run python -m app.eval.run_all --seeds 1 2 3 4 5`
- Live mode: `cd backend && uv sync --extra live`, set `CHRONO_MODE=live` + keys in `.env`, start the backend, then
  `uv run python -m app.live_demo`; Neo4j tests: `uv run python -m pytest -q -m neo4j`
- `cd backend && uv run pre-commit install` (ruff + offline pytest hooks, `.pre-commit-config.yaml`)
- `cd frontend && npm install && npm run dev` (http://localhost:5173)

## Coding conventions
- Type hints everywhere; Pydantic models for all API I/O; dataclasses for engine internals.
- Dates: engine uses Python `date`; API uses ISO-8601 strings.
- No global mutable state except the app-level `Store` instance created in `main.py`.
- Small modules (< ~300 lines). Docstrings explain *why*, not what.
- Each feature F1–F5 lives in its own module and has its own test file.
- Never commit secrets. `.env` is git-ignored; `.env.example` lists every variable.
