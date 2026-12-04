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
- [x] Phase 2 — Pure engine port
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

### Phase 2 — Pure engine port ✅
- Built: `backend/app/engine/*` (types, timeutil, registry F1, changetype F3, belief F2, revision = Algorithm 1,
  query F4 + general hop executor with contested branches, planner (offline template planner/writer), summaries F5,
  trace + sinks, store InMemoryStore, llm_port OfflineLLM, baselines) and `backend/app/synth/{generator,questions}.py`.
  Every decision emits TraceEvents (INGEST/F1/CORROBORATE/F3/F2/F5/F4); tracing is skipped entirely when the sink is disabled.
- Tests: **73 passed** (`uv run python -m pytest -q`): F1–F5 unit files, the 10 named revision cases, engine purity,
  and the regression test which imports the prototype and asserts identical claims, per-type accuracies and LLM-call
  counts for NewestWins, LatestDocument, ChronoGraph and all 4 ablations on seeds 1–5 and 7.
- Seed 7, port vs prototype (both actually run; identical):

| System | current_ceo | asof_ceo | multihop | board | hq | revenue | overall | LLM calls |
|---|---|---|---|---|---|---|---|---|
| NewestWins (port) | 0.6167 | 0.9351 | 0.0000 | 0.0000 | 0.9667 | 0.9643 | 0.7093 | 1449 |
| NewestWins (proto) | 0.6167 | 0.9351 | 0.0000 | 0.0000 | 0.9667 | 0.9643 | 0.7093 | 1449 |
| LatestDocument (port) | 0.6333 | 0.9416 | 0.0000 | 0.0000 | 0.9667 | 0.9643 | 0.7115 | 0 |
| LatestDocument (proto) | 0.6333 | 0.9416 | 0.0000 | 0.0000 | 0.9667 | 0.9643 | 0.7115 | 0 |
| ChronoGraph (port) | 0.9833 | 0.9675 | 0.9545 | 0.7500 | 0.9667 | 0.9690 | 0.9526 | 77 |
| ChronoGraph (proto) | 0.9833 | 0.9675 | 0.9545 | 0.7500 | 0.9667 | 0.9690 | 0.9526 | 77 |
| −F1 (port) | 0.9833 | 0.9675 | 0.9545 | 0.0000 | 0.9500 | 0.1429 | 0.5198 | 526 |
| −F1 (proto) | 0.9833 | 0.9675 | 0.9545 | 0.0000 | 0.9500 | 0.1429 | 0.5198 | 526 |
| −F2 (port) | 0.5667 | 0.8182 | 0.7662 | 0.7500 | 0.9333 | 0.9714 | 0.8667 | 77 |
| −F2 (proto) | 0.5667 | 0.8182 | 0.7662 | 0.7500 | 0.9333 | 0.9714 | 0.8667 | 77 |
| −F3 (port) | 0.2667 | 0.2727 | 0.2597 | 0.7500 | 0.5500 | 0.9714 | 0.6432 | 5 |
| −F3 (proto) | 0.2667 | 0.2727 | 0.2597 | 0.7500 | 0.5500 | 0.9714 | 0.6432 | 5 |
| −F4 (port) | 0.9833 | 0.9675 | 0.0000 | 0.7500 | 0.9667 | 0.9690 | 0.7907 | 77 |
| −F4 (proto) | 0.9833 | 0.9675 | 0.0000 | 0.7500 | 0.9667 | 0.9690 | 0.7907 | 77 |

- Design decisions / spec gaps (behaviour kept identical to the prototype, nothing "improved"):
  1. Engine time = integer `yyyymmdd` keys (`engine/timeutil.py`), as SPEC §12.1 allows. The prototype's arithmetic creates
     non-calendar keys (e.g. `20230100`, `+lag` days); they keep correct ordering. API converts to/from ISO.
  2. The F3 fallback gap is `+5000` key units (prototype). SPEC §5 says "≈ 6 months", but on yyyymmdd keys `+5000` actually
     means "starts in a later calendar year". Kept as the prototype (config `fallback_gap=5000`); SPEC's
     `fallback_gap_days=182` is therefore not used. Flagging for review — changing it would change the regression numbers.
  3. The prototype charges 1 cardinality LLM call per distinct relation, even for seed relations. Evaluation/regression
     therefore runs with a cold-start registry (`EngineConfig(seeded_registry=False)`); OfflineLLM's cardinality rule yields
     exactly the seed table for all synthetic relations (tested). The API/demo uses the seeded registry (SPEC §4).
  4. `Store.put_edge(e, key)` takes the key explicitly (key depends on cardinality and the F1 ablation flag).
- Known issues: none in this phase.
