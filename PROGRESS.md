# ChronoGraph — build progress

Autonomous build run (started 2026-12-04). Phases from `docs/PROMPTS.md`.

## Environment notes
- Repo root = this folder (SPEC §2 shows it as `chronograph/`).
- `uv` and Node were not on PATH; both are available from Pinokio's miniforge:
  `D:\pinokio\bin\miniforge\Library\bin\uv.exe` (uv 0.11) and `D:\pinokio\bin\miniforge\node.exe` (Node 24, npm 11).
  Python 3.11 is provided by uv (`uv python list`). System Python is 3.13.
- Docker CLI is installed but Docker Desktop was not running at start.

## Checklist
- [x] Phase 1 — Skeleton and tooling
- [ ] Phase 2 — Pure engine port
- [ ] Phase 3 — Evaluation harness
- [ ] Phase 4 — API with live trace
- [ ] Phase 5 — Frontend: Live Trace + Sources
- [ ] Phase 6 — Frontend: Timeline, Compare, Results
- [ ] Phase 7 — Live mode: Neo4j + graphiti-core + real LLM
- [ ] Phase 8 — Polish, docs, packaging

## Phase notes

### Phase 1 — Skeleton and tooling ✅
- Built: repo skeleton per SPEC §2 (backend uv project, FastAPI app factory with CORS + `{error, detail}` errors,
  `GET /api/health`; Vite+React18+TS+Tailwind3 shell with the 5 tabs; docker-compose neo4j:5.26 with volumes +
  healthcheck + password from .env; .env.example; .gitignore; README stub).
- Checks: `curl /api/health` → `{"status":"ok","mode":"offline",...}`; `npm run build` OK; Vite dev server serves the
  shell on :5173 and proxies `/api` to :8000.
- Known issues: Windows Application Control blocks uv's venv trampoline and console-script `.exe` shims on this machine.
  Workaround: venv created with `python3.11 -m venv`, commands run as `uv run python -m uvicorn|pytest`
  (CLAUDE.md updated). Neo4j not started (Docker Desktop not running) — only needed for Phase 7.
- Commands: backend `cd backend && uv run python -m uvicorn app.main:app --reload --port 8000`;
  frontend `cd frontend && npm run dev`; Neo4j `docker compose up -d neo4j`.
