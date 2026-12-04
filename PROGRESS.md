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
- [x] Phase 3 — Evaluation harness
- [x] Phase 4 — API with live trace
- [x] Phase 5 — Frontend: Live Trace + Sources
- [x] Phase 6 — Frontend: Timeline, Compare, Results
- [x] Phase 7 — Live mode: Neo4j + graphiti-core + real LLM
- [x] Phase 8 — Polish, docs, packaging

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

### Phase 3 — Evaluation harness ✅
- Built: `app/eval/metrics.py` (accuracy, robustness, ECE/Brier, exact McNemar, timing, tracemalloc peak),
  `app/eval/experiments.py` (experiments 1–8), CLI `uv run python -m app.eval.run_all --seeds 1 2 3 4 5`
  writing `results/<name>.json` with timestamp + git commit + seeds, and `results/index.json`. Full run ≈ 33 s.
- Tests: 76 passed (added metrics + run_all tests).
- Output of `run_all --seeds 1 2 3 4 5` (numbers copied from results/*.json produced by that run):

```
Main (5-seed mean ± sd)

| System | current_ceo | asof_ceo | multihop | board | hq | revenue | overall | robustness | LLM calls |

|---|---|---|---|---|---|---|---|---|---|

| NewestWins | 0.680 ± 0.027 | 0.926 ± 0.020 | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.943 ± 0.032 | 0.962 ± 0.009 | 0.710 ± 0.004 | 0.000 | 1434 |

| LatestDocument | 0.697 ± 0.027 | 0.945 ± 0.015 | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.947 ± 0.027 | 0.963 ± 0.009 | 0.715 ± 0.002 | 0.022 | 0 |

| UniformTrust | 0.747 ± 0.038 | 0.970 ± 0.010 | 0.918 ± 0.025 | 0.717 ± 0.053 | 0.943 ± 0.032 | 0.962 ± 0.009 | 0.924 ± 0.009 | 0.175 | 93 |

| LearnedFromUniform | 0.890 ± 0.045 | 0.900 ± 0.025 | 0.863 ± 0.043 | 0.717 ± 0.053 | 0.943 ± 0.032 | 0.958 ± 0.005 | 0.911 ± 0.017 | 0.805 | 93 |

| ChronoGraph | 0.963 ± 0.036 | 0.978 ± 0.011 | 0.944 ± 0.029 | 0.717 ± 0.053 | 0.960 ± 0.022 | 0.968 ± 0.008 | 0.948 ± 0.006 | 0.921 | 93 |



Seed 7: {'NewestWins': '644/908 = 0.7093', 'LatestDocument': '646/908 = 0.7115', 'UniformTrust': '839/908 = 0.9240', 'LearnedFromUniform': '841/908 = 0.9262', 'ChronoGraph': '865/908 = 0.9526'}

McNemar seed 7: {'ChronoGraph_vs_NewestWins': (221, 0, '5.93e-67'), 'ChronoGraph_vs_LatestDocument': (219, 0, '2.37e-66'), 'ChronoGraph_vs_UniformTrust': (26, 0, '2.98e-08'), 'ChronoGraph_vs_LearnedFromUniform': (28, 4, '1.93e-05')}



Ablation (5-seed mean)

| Variant | current_ceo | asof_ceo | multihop | board | hq | revenue | overall | LLM calls |

|---|---|---|---|---|---|---|---|---|

| full | 0.963 | 0.978 | 0.944 | 0.717 | 0.960 | 0.968 | 0.948 | 92.6 |

| -F1 | 0.923 | 0.943 | 0.909 | 0.000 | 0.953 | 0.140 | 0.501 | 540.0 |

| -F2 | 0.697 | 0.860 | 0.813 | 0.717 | 0.953 | 0.960 | 0.884 | 92.6 |

| -F3 | 0.237 | 0.253 | 0.247 | 0.717 | 0.567 | 0.971 | 0.636 | 5.0 |

| -F4 | 0.963 | 0.978 | 0.000 | 0.717 | 0.960 | 0.968 | 0.789 | 92.6 |



F5: {'dirty_refreshes': 119, 'dirty_refreshes_new_edge_only': 119, 'full_refreshes': 720} time dirty 0.0068s vs full 0.0314s



SPEC §13.3 check:

  ChronoGraph: expected 0.948 got 0.9480 -> MATCH

  NewestWins: expected 0.71 got 0.7103 -> MATCH

  LatestDocument: expected 0.715 got 0.7152 -> MATCH

  -F1: expected 0.501 got 0.5013 -> MATCH

  -F2: expected 0.884 got 0.8843 -> MATCH

  -F3: expected 0.636 got 0.6358 -> MATCH

  -F4: expected 0.789 got 0.7893 -> MATCH
```
- Also verified against the prototype's own output: attack sweep identical; learned trust per source identical.
  Attack sweep (current-CEO acc, seeds 1–3) at false_rate 0.5: NewestWins 0.000, LatestDocument 0.044, ChronoGraph 0.956.
  Scaling (seed 7): 2000 companies / 75,956 claims → ChronoGraph 2,756 LLM calls vs NewestWins 48,771, ~94 µs/claim, 43 MB peak.
  Calibration (5 seeds pooled, n=311 disputed CEO edges): ECE 0.175, Brier 0.116.
- Notes: UniformTrust = r fixed at 0.6; LearnedFromUniform = all priors 0.5 (not in the prototype; no expected values to
  compare). F5 reports both the spec's state-aware dirty count and the prototype's new-edge-only count (equal here: 119).
- Known issues: none.

### Phase 4 — API with live trace ✅
- Built: routers for every SPEC §14 endpoint (+ `/workspace`, `/entities`, `/batches`, `/compare`, `/explain`,
  `/summaries/refresh`, `/eval/jobs/{id}`), `services/workspace.py` (engine + both baselines over one claim log;
  ablation replicas rebuilt from the log for Compare), `services/answers.py` (plan → F4 → writer → baselines, ground
  truth from the demo story / generator), `services/broadcaster.py` (SSE, paced publish, `Last-Event-ID` resume),
  `synth/demo_acme.py` (15 claims, 5 sources). Trace delay `TRACE_DELAY_MS` (default 150 ms; per-batch `delay_ms`).
- Tests: **85 passed** (9 new API tests: demo flow, SSE + reconnect, attack + re-run, Compare ablations, timeline,
  registry, summaries dirty/refresh, episodes, synthetic ground truth, eval job + results).
- curl walkthrough (real server, outputs as returned):
  - `curl -X POST localhost:8000/api/workspace/load-demo` → `batch_id b_1, n_claims 15, n_edges 13, llm_calls {chronograph: 1, newest_wins: 9}`
  - `curl -X POST localhost:8000/api/questions/batch -H "Content-Type: application/json" -d '{"questions":[<4 demo questions>]}'` → `b_2`
  - `curl -N localhost:8000/api/trace/b_2/stream` → `event: trace` frames (PLAN, F4, ANSWER, BASELINE …) then `event: done`
  - `curl localhost:8000/api/answers/b_2` → ChronoGraph correct on all 4 (Rahul Mehta; 12 Cr; Zenith Labs; 4 board members).
    NewestWins: Vikram Das ✗, 12 Cr ✓, Acme ✗, [Divya Nair] ✗. LatestDocument: Vikram Das ✗, 12 Cr ✓, Acme ✗, 3 of 4 members ✗.
  - `curl -X POST localhost:8000/api/attack -d '{"source_id":"forum_1","object":"Vikram Das","valid_from":"2026-10-15"}'`
    → trace: INGEST, F1, CORROBORATE, F2 "Belief: Rahul Mehta 0.77 — settled", forum_1 trust 0.400→0.364, forum_0 0.364→0.333.
  - Re-run "Who is Acme's CEO now?" → ChronoGraph still Rahul Mehta (belief 0.77); both baselines say Vikram Das.
- Known issues: in offline mode the `cypher` field shows the equivalent Neo4j query for the operation (the live store
  runs it); free-text `POST /episodes` returns 400 offline by design.

### Phase 5 — Frontend: Live Trace + Sources ✅
- Built: typed API client (`src/api/types.ts` mirrors backend JSON, `client.ts`), SSE hook with exponential-backoff
  reconnect resuming after the last `seq` (backend gained `?after=` on the stream), app-state context, components
  (TraceEvent cards per stage with Cypher collapsible, animated BeliefBar, TrustBadge with live delta flash, StateChip,
  QuestionBatch editor, Sparkline), Live Trace page (sources + Load demo / + Add source / Inject false source, batch
  editor, streaming trace, side-by-side answers with correct/wrong chips, batch status, LLM-cost card) and Sources page
  (editable priors, agree/disagree, reliability history sparkline, F1 registry editor, F5 summaries with dirty flags).
  Tabs stay mounted after first visit so a running stream survives tab switches. No placeholder data anywhere.
- Checks: `npm run build` (tsc strict + vite) passes; backend 85 tests pass. Drove the real app in headless Chrome
  (playwright-core + system Chrome): Load demo → trace streams (INGEST/F1/F3/F2/CORROBORATE/F5) → Run batch → 21 events,
  ChronoGraph correct 4/4, Newest-wins wrong on CEO / multihop / board, Latest-doc wrong on CEO / multihop / board →
  Inject false source (forum_1 says Vikram Das) → F2 settles, forum_1 0.400→0.364, forum_0 0.364→0.333 badges flash →
  Sources tab shows histories and registry. No console errors.
- Demo walk-through: (1) Live Trace → **Load demo**; watch F3 classify UPDATE/REFINE/CORRECTION and F2 reject the forum
  post. (2) **Run batch** with the 4 suggested questions; click a question in *Batch status* to see the three systems side by
  side. (3) **Inject false source** → re-run; ChronoGraph keeps Rahul Mehta, baselines switch. (4) Sources tab: priors,
  learned trust, registry, summaries.
- Known issues: Timeline/Compare/Results tabs were placeholders until Phase 6 (now built).

### Phase 6 — Frontend: Timeline, Compare, Results ✅
- **Timeline**: entity + relation pickers, as-of slider (t_q, dashed line), custom SVG year-axis timeline with one bar per
  edge coloured by state (SUPPORTED blue, SUPERSEDED grey, RETRACTED red struck-through, REFINED teal, CONTESTED amber dashed,
  REJECTED light red), hover tooltip (sources with reliability, belief, change type), click → edge details, React Flow
  "graph as of t_q", Newest-wins belief at t_q. "Show F4 hops" calls `/api/explain` and draws hop 1 (t1) on the
  anchor lane, hop 2's lane (e.g. Rahul Mehta EMPLOYED_BY) with t2 = before_start and a purple arrow between them.
- **Compare**: questions × systems table; F1–F4 toggles call `/api/compare` with ablation flags (backend rebuilds the
  engine from the claim log); ablated column shown next to the full one, rows whose correctness changes highlighted.
  Demo with F2+F4 off: full ChronoGraph 4/4, ablated 2/4 (CEO → Vikram Das; multihop → no answer), Newest-wins 1/4, Latest-doc 1/4.
- **Results**: reads only `/api/eval/results`; empty state + "Run evaluation" (background job, polled); 4 KPI tiles,
  accuracy-by-type bars, attack sweep, ablation heatmap (single-hue sequential), calibration diagram, LLM-call scaling
  (log y), learned trust vs prior, F5 monthly bars, noise/late tables, sensitivity, McNemar. Every chart has a legend and
  a table view; palette validated with the dataviz validator (contrast WARN on 4 slots → table views provided).
- Checks: `npm run build` OK (vendor chunks split; one >500 kB recharts chunk warning remains, harmless). Drove all
  three tabs in headless Chrome, no console errors; screenshots reviewed.
- Known issues: light theme only; timeline SVG is fixed 860 px wide (scrolls on small screens).

### Phase 7 — step 1: installed graphiti-core API (inspected from site-packages, not guessed)
- Versions installed by `uv sync --extra live`: **graphiti-core 0.32.1** (with `[anthropic,google-genai]` extras), **neo4j driver 6.4.1**.
- `Graphiti(uri, user, password, llm_client=None, embedder=None, cross_encoder=None, store_raw_episode_content=True,
  graph_driver=None, max_coroutines=None, …)`; `await graphiti.build_indices_and_constraints(delete_existing=False)`.
- `await graphiti.add_episode(name, episode_body, source_description, reference_time: datetime, source=EpisodeType.message,
  group_id=None, uuid=None, update_communities=False, entity_types=None, excluded_entity_types=None,
  previous_episode_uuids=None, edge_types=None, edge_type_map=None, custom_extraction_instructions=None, saga=None, …)
  -> AddEpisodeResults` with fields `episode, episodic_edges, nodes: list[EntityNode], edges: list[EntityEdge], communities, community_edges`.
- `EntityEdge`: `uuid, group_id, source_node_uuid, target_node_uuid, created_at, name, fact, fact_embedding, episodes,
  expired_at, valid_at, invalid_at, reference_time, attributes`. `EntityNode`: `uuid, name, group_id, labels, created_at,
  name_embedding, summary, attributes`. `EpisodeType`: message | json | text | fact_triple.
- LLM clients (all take `LLMConfig(api_key, model, base_url, temperature=1, max_tokens=16384, small_model)`):
  `OpenAIClient(config)`, `GeminiClient(config)`, `AnthropicClient(config)`, `OpenAIGenericClient(config)` (OpenAI-compatible
  servers such as Ollama). All expose `async generate_response(messages: list[Message(role, content)], response_model=<pydantic>, …) -> dict`.
- Embedders: `OpenAIEmbedder(OpenAIEmbedderConfig(embedding_model, api_key, base_url, embedding_dim))`,
  `GeminiEmbedder(GeminiEmbedderConfig(embedding_model, api_key))`. Rerankers: `OpenAIRerankerClient(config)`,
  `GeminiRerankerClient(config)`. Anthropic has no embedder → needs an OpenAI or Gemini key for embeddings.
- Telemetry env var: `GRAPHITI_TELEMETRY_ENABLED` (default true; we set false).
- Plan used: `add_episode` into a dedicated `group_id`; read `result.edges` + `result.nodes`; convert each edge to a `Claim`
  (normalise relation incl. direction, valid_at → valid_from, cue lexicon on fact + episode text, confidence from hedge words);
  ChronoGraph then ingests the claims into its own `FACT` edges. Graphiti's own invalidation is ignored for answering.
  `custom_extraction_instructions` is used to steer relation names toward the canonical set (no custom edge-type hooks needed).

### Phase 7 — steps 2–5 (code complete; live run NOT executed yet)
- Built: `graph/cypher/schema.cypher`; `graph/neo4j_store.py` (Store protocol on Neo4j: one write transaction per key with an
  identity map so the engine's in-place mutation and `e is new` semantics hold; FACT edges keyed by `key_json`; reuses
  Graphiti's `:Entity` nodes by name, creates `:ChronoEntity` otherwise; sources + `:CardinalityRule` persisted);
  `engine/cues.py` (SPEC §10.4 lexicon + hedge confidence, pure); `registry.canonical()` (relation + direction flip for
  "X is CEO of Y" phrasing); `graph/graphiti_adapter.py` (add_episode → EntityEdges → Claims, provider factories for
  openai/gemini/anthropic/ollama, LLM-call counter); `graph/llm_live.py` (LiveLLM: structured Pydantic outputs, offline-rule
  fallbacks marked `decided_by="fallback"`, low-trust sources can never be "updated" by the model); `services/live.py`
  (start-up never crashes; problems reported by /api/health and 503 on text ingest); `app/live_demo.py` (4 paragraphs about
  fictional "Nimbus Robotics"); UI "+ Add episode" (text in live mode, one structured claim offline); reset keeps the mode.
- Tests: 113 passed, 4 skipped (the 4 Neo4j integration tests skip: Neo4j not reachable). Regression numbers unchanged.
  New: `tests/test_live_adapter.py` (28: conversion, cues, direction, LiveLLM with a fake client incl. fallbacks, start-up
  without Neo4j), `tests/test_neo4j_store.py` (4, incl. "demo story on Neo4j == in-memory").
- Known issues / not done: live run with a real LLM + Neo4j not executed (Docker daemon not running, no API key in `.env`).
  ChronoGraph facts in Neo4j are cleared at each server start (baselines and ablation replicas are rebuilt from the
  in-session claim log, so keeping old facts would make the comparison inconsistent); Graphiti's own graph is kept.

### Phase 8 — Polish, docs, packaging ✅
- Built: README (Windows/Docker Desktop setup, offline demo in 3 commands, live setup, reproducing results, screenshots in
  `docs/screenshots/`), `docs/ARCHITECTURE.md` (Mermaid: components, data model, revision sequence; graphiti-core 0.32.1
  findings; failure behaviour), `.pre-commit-config.yaml` (ruff + offline pytest via uv), `.github/workflows/ci.yml`
  (backend ruff + pytest, frontend `npm ci && npm run build`).
- Re-ran `run_all --seeds 1 2 3 4 5` after the Phase 7 engine refactor: all SPEC §13.3 numbers still match
  (CG .948, NW .710, LD .715, −F1 .501, −F2 .884, −F3 .636, −F4 .789).
- Fresh clone check (clone → README steps): found and fixed one bug: without the `live` extra LiveLLM could not build
  messages, so 3 LiveLLM tests failed. LiveLLM now uses a local stand-in with the same shape. After the fix: 113 passed,
  4 skipped; ruff clean; frontend build ok; demo loads and the question batch runs in Chrome with no console errors.
- Known issues: on this machine Application Control blocks the venv that uv creates, so the README fallback
  (`py -3.11 -m venv backend\.venv`) was needed. The live run is still pending (see Phase 7).

### Phase 7: real-LLM verification with Gemini (key in git-ignored `.env`)
- `app/live_check.py` runs graphiti-core's real `extract_nodes`/`extract_edges` with Gemini on the 4 Nimbus paragraphs,
  then the ChronoGraph adapter, an in-memory engine with LiveLLM, and the answers. Result, run twice: 4/4 correct
  (CEO Meera Iyer: the forum rumour lost the F2 dispute at belief 0.79; FY2024 revenue 36 Cr via an F3 correction;
  before joining: Orion Systems; board: Anil Kapoor + Sara Thomas). Newest-wins answered Daniel Roy and Sara Thomas
  only. 8 Graphiti LLM calls + 1 ChronoGraph F3 call, 0 fallbacks, about 2–4 s per paragraph with `gemini-3.5-flash-lite`.
- Bugs this run found and fixed:
  - `canonical("CEO_OF")` flipped edges that were already in canonical direction.
  - Edge direction is now read from the fact text ("CEO of X", "X's board").
  - Cue words now come only from sentences that mention both endpoints.
  - A revenue text pattern supplements Graphiti, which does not treat amounts as entities.
  - LiveLLM retries rate-limit and 503 errors with backoff.
  - Graphiti's retired Gemini default models are replaced with explicit `LLM_MODEL`, `LLM_SMALL_MODEL` and
    `EMBEDDING_MODEL` settings.
  - The question endpoints run in worker threads, so slow LLM calls don't block SSE.
  - Tests are pinned to offline mode, whatever `.env` says.
- Added `start.ps1`, a one-command launcher. It was tested in `-Offline` mode: the API and frontend came up.
- Tests: 118 passed, 4 skipped (Neo4j). The prototype regression numbers are unchanged.
- Still pending: the Neo4j-backed run. Docker Desktop is installed but cannot start because WSL is not installed.
  Fix: run `wsl --install` as administrator, reboot, then `.\start.ps1 -LiveDemo`.

### Phase 7: full live run (Neo4j 5.26 in Docker + graphiti-core 0.32.1 + Gemini `gemini-3.5-flash-lite`) ✅
- `.\start.ps1 -LiveDemo` (launcher → Neo4j → backend → frontend → live demo) took 159 s end to end. Answers on the
  4 Nimbus paragraphs: ChronoGraph 4/4 (Meera Iyer; 36 Cr; Orion Systems; Anil Kapoor + Sara Thomas). Newest-wins 0/4
  (Daniel Roy; 40 Cr; Nimbus Robotics; Sara Thomas). The forum rumour lost the F2 dispute at belief 0.79, and
  forum_0's trust fell from 0.40 to 0.36.
- UI on the live stack (headless Chrome):
  - free-text episode via "+ Add episode": about 23 s, and the new board member appears in the trace and answers;
  - live question batch: PLAN/ANSWER carry "1 LLM call";
  - Load demo (Acme) on Neo4j, then Run batch: 4/4 correct;
  - Timeline, Compare, Sources and Results tabs load.
- Tests with Neo4j running: 126 passed, 0 skipped (including "demo on Neo4j == in-memory").
- Bugs found by the live run and fixed:
  - `schema.cypher` was split on a `;` inside a comment.
  - `record.data()` turned FACT relationships into tuples; the store now returns `properties(f)`.
  - Extraction now retries Gemini 429/503 errors that Graphiti's own 2 retries don't cover, walking the cause chain.
  - The extraction instructions now keep rumoured claims, which the small model sometimes dropped.
  - Live workspaces now get suggested questions built from the stored facts.
  - A writer faithfulness guard rejects LLM answer text that omits a value or says "no valid fact" when values
    exist; the deterministic writer is used instead.
  - Trace labels now show who planned and wrote (`llm:planner` / `fallback:*`) instead of a hard-coded label.
  - `start.ps1` finds per-user Docker installs.
- Known limits:
  - The free-tier Gemini key hits per-minute quotas. Calls are retried, but a batch of 5 questions can take a few
    minutes.
  - `gemini-3.5-flash-lite` extraction is nondeterministic: graph details such as board valid_at vary between runs.
  - Graphiti logs "equivalent index already exists" at start-up. This is harmless.

