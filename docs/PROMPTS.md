# How to build ChronoGraph with Claude Code — phase prompts

Paste ONE prompt at a time into Claude Code (VS Code panel). Wait for it to finish, check the
result yourself (run the app / tests), commit with git, then paste the next one.
If something breaks, describe the error in plain words and paste the terminal output.

Tip: do NOT run `/init` (CLAUDE.md already exists and Claude Code reads it automatically).
Use Plan mode (Shift+Tab) for Phase 0.

---------------------------------------------------------------------------------------------
## Phase 0 — Plan (no code)
```
Read CLAUDE.md, docs/SPEC.md and reference/chronograph_proto.py completely.
Then give me: (1) a short summary of what you will build, (2) any contradictions or gaps
you found in the spec, (3) questions you need answered, (4) the exact list of files you will
create in Phase 1. Do not write code yet.
```

## Phase 1 — Skeleton and tooling
```
Phase 1. Create the repository skeleton exactly as SPEC §2: backend with uv/pyproject
(FastAPI, pydantic-settings, uvicorn, pytest, ruff, httpx), frontend with Vite + React + TS +
Tailwind, docker-compose.yml with neo4j:5.26 (APOC not required, volumes, healthcheck,
password from .env), .env.example (SPEC §16), .gitignore, README stub, GET /api/health.
Initialise git. Show me the commands to start backend, frontend and Neo4j, run them, and
confirm /api/health returns JSON and the frontend shows a blank app shell with the 5 tabs.
Stop after that.
```

## Phase 2 — Pure engine port (most important phase)
```
Phase 2. Implement backend/app/engine/* (types, registry F1, changetype F3, belief F2,
revision, query F4, summaries F5, trace, store InMemoryStore, llm_port OfflineLLM, baselines)
and backend/app/synth/* (generator, questions) by PORTING reference/chronograph_proto.py
exactly, following SPEC §3–§12. Use dates as SPEC §12.1 explains so results stay identical.
Every decision must emit TraceEvents (SPEC §8). Write all tests in SPEC §17.1 and the
regression test SPEC §17.2. Run pytest and show me: number of tests passed, and a table of
per-type accuracy for all systems on seed 7 next to the prototype's numbers. They must be
identical. Do not touch the API or frontend in this phase.
```

## Phase 3 — Evaluation harness
```
Phase 3. Implement backend/app/eval/* (SPEC §13): metrics (accuracy, robustness, ECE, Brier,
exact McNemar), all experiments 1–8, CLI `python -m app.eval.run_all` writing results/*.json
with a timestamp and git commit hash. Run it with seeds 1–5 and show me the main table,
ablation table and the F5 counts. Check them against the expected values in SPEC §13.3.
```

## Phase 4 — API with live trace
```
Phase 4. Implement the FastAPI routers in SPEC §14 for OFFLINE mode, a workspace service
holding the Store, the Acme demo (SPEC §12.2) and the SSE trace broadcaster. Question batch
runs answer each question with ChronoGraph and both baselines and stream TraceEvents as
they happen (small delay configurable, default 150 ms, so the UI can animate). Add
test_api.py using httpx. Show me curl examples for: load demo, run the 4 demo questions,
read the trace, inject a false source, re-run.
```

## Phase 5 — Frontend: Live Trace + Sources
```
Phase 5. Build the Live Trace and Sources tabs (SPEC §15 items 1 and 5) using
reference/ui/trace.html as the visual reference. Typed API client mirroring backend models,
SSE hook with reconnect, animated belief bars, trust badges that update when F2 settles a
dispute, "Load demo", "Inject false source" and "Run batch" buttons. No placeholder data:
everything comes from the API. Then run both servers and walk me through the demo flow.
```

## Phase 6 — Frontend: Timeline, Compare, Results
```
Phase 6. Build the Timeline, Compare and Results tabs (SPEC §15 items 2–4). Timeline uses
state colours, hover details and the two-hop arrows; Compare supports feature toggles that
call the backend with ablation flags; Results reads only /api/eval/results and has an empty
state and a "Run evaluation" button. Use Recharts. Show screenshots or describe each page.
```

## Phase 7 — Live mode: Neo4j + graphiti-core + real LLM
```
Phase 7. Implement live mode (SPEC §10.2–10.4 and §7.3 live planner/writer):
1) First inspect the INSTALLED graphiti-core source and docs and tell me the exact API you
   will use (add_episode signature, returned objects, client classes for OpenAI/Gemini/Ollama).
   Wait for my OK before coding the adapter.
2) Neo4jStore with schema/constraints from cypher/schema.cypher, one write transaction per key.
3) graphiti_adapter: episode text -> Graphiti extraction -> Claims (relation normalisation,
   cue lexicon, confidence) -> ChronoGraph ingest. Count real LLM calls.
4) LiveLLM implementing classify_change, classify_cardinality, plan, write with
   structured outputs and fallbacks.
5) Neo4j integration tests (skipped when DB absent).
Then show me a live run with 4 short news-style paragraphs about a fictional company.
```

## Phase 8 — Polish, docs, packaging
```
Phase 8. Write README (setup for Windows with Docker Desktop, offline demo in 3 commands,
live mode setup, how to reproduce results), docs/ARCHITECTURE.md with Mermaid diagrams
(architecture, data model, revision sequence), add ruff + pytest to a pre-commit config and a
GitHub Actions workflow running offline tests. Fix all lint warnings. Final check: fresh
clone -> follow README -> demo works. Report anything not done.
```

---------------------------------------------------------------------------------------------
## Useful follow-up prompts
- "Run pytest and fix failures without changing test expectations unless the spec says so."
- "Explain what changed in this phase file by file, in 10 lines."
- "The UI shows X but the API returns Y — find the bug."
- "Add a question type: <describe>. Update planner, answer policy, tests and UI."
