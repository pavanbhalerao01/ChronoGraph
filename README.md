# ChronoGraph

ChronoGraph is a temporal GraphRAG system that answers questions about facts that change over time. It runs on top of
[graphiti-core](https://github.com/getzep/graphiti) and Neo4j. Graphiti's conflict rule is "the newest claim always
wins". ChronoGraph replaces that rule with five features:

| | Feature | What it does |
|---|---|---|
| F1 | Cardinality gate | Relation types are *functional*, *multi-valued*, *time-series* or *immutable*. Only facts that can actually conflict compete. A new board member does not replace the old ones, and 2023 revenue does not conflict with 2024 revenue. |
| F2 | Evidence-weighted belief and learned source trust | Disputes are settled by how much support each side has from reliable sources. Each source's reliability is learned from how its past disputes were settled. |
| F3 | Change-type semantics | Every conflict is classified as an **update**, **correction**, **refinement** or **dispute**, and each type changes the timeline differently. |
| F4 | Per-hop temporal assembly | In a multi-hop question, each hop is evaluated at its own time. For "where did the 2025 CEO work *before joining*?", the second hop is read on the day before the CEO started. |
| F5 | Revision-triggered summary refresh | Only the summaries that cover revised facts are regenerated. |

A React UI shows every decision as it happens (live trace), a timeline per entity, and a side-by-side comparison with two
baselines: Graphiti-style *newest-wins* and *latest-document* vector RAG.

The full specification is in [docs/SPEC.md](docs/SPEC.md). The design and Graphiti integration notes are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). The build log is in [PROGRESS.md](PROGRESS.md).

![Live trace](docs/screenshots/live_trace.png)

---

## 1. Requirements (Windows 10/11)

| Tool | Needed for | Install |
|---|---|---|
| Python **3.11** | backend | `uv python install 3.11` or python.org |
| [uv](https://docs.astral.sh/uv/) | Python dependencies | `powershell -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| Node.js **20+** and npm | frontend | nodejs.org (LTS) |
| Docker Desktop | **live mode only** (Neo4j) | docker.com, then start Docker Desktop |
| An LLM API key (OpenAI, Gemini or Anthropic), or Ollama | **live mode only** | see §3 |

Offline mode needs **no** API key, **no** Docker and **no** Neo4j.

> **Windows Application Control / Smart App Control.** Some managed machines block the small `.exe` launchers that
> uv creates (`uvicorn.exe`, `pytest.exe`, or the venv's `python.exe`). All commands below therefore use
> `uv run python -m …`. If `uv sync` creates a venv that cannot start, create it with the regular Python installer
> first: `py -3.11 -m venv backend\.venv`, then run `uv sync` again (uv reuses the existing venv).

## 2. One-command start (recommended)

```powershell
.\start.ps1              # uses CHRONO_MODE from .env; live mode also starts Neo4j in Docker
.\start.ps1 -Offline     # offline demo: no Docker, no Neo4j, no API key
.\start.ps1 -LiveDemo    # live mode + runs the 4-paragraph live demo once the API is up
```
The script finds `uv` and `npm` even when they are not on PATH, and it creates the venv on first run. It opens two
windows (backend on :8000, frontend on :5173) and then your browser. If script execution is blocked, run
`powershell -ExecutionPolicy Bypass -File .\start.ps1`.

## 2b. Offline demo in 3 commands (manual)

Open two terminals in the repository root.

```powershell
# terminal 1: backend on http://localhost:8000
cd backend; uv sync; uv run python -m uvicorn app.main:app --port 8000
```
```powershell
# terminal 2: frontend on http://localhost:5173
cd frontend; npm install; npm run dev
```
Then open **http://localhost:5173** and press **Load demo**.

(In Git Bash, or in PowerShell 7, `&&` works in place of `;`.)

### What to click (about 5 minutes)

1. **Live Trace → Load demo.** Fifteen claims about the fictional company *Acme* stream in. Each claim shows its
   F1 → F3 → F2 → F5 decisions, the Cypher that the live store runs, and the change in source trust.
2. **Run batch.** Four questions run in parallel. The right panel compares ChronoGraph with the two baselines on
   each one: the current CEO, 2024 revenue (a restatement, so a correction), "where did the 2025 CEO work before
   joining" (the F4 per-hop time), and the board (multi-valued, so F1).
3. **Inject false source.** A forum claims that "Vikram Das" is the new CEO. F2 weighs the evidence and rejects the
   claim, and the forum's trust drops. Run the batch again. ChronoGraph still answers correctly, while newest-wins
   switches to Vikram Das.
4. **Timeline.** Choose *Acme / CEO_OF* and drag the as-of slider. Press **Show F4 hops** to draw the two hop times.
5. **Compare.** Turn F1–F4 off one at a time. Rows highlighted red are the questions that feature fixes. You can
   also switch to the synthetic world (seed 7, 908 questions).
6. **Results.** Shows the experiment JSON files from §4, or press *Run evaluation*. Every number in the UI comes from
   code that ran.
7. **Sources.** Edit a source's prior to see belief change. You can also set relation cardinalities by hand and view
   the summaries F5 refreshed.

| | |
|---|---|
| ![attack](docs/screenshots/attack.png) | ![timeline](docs/screenshots/timeline_hops.png) |
| ![compare](docs/screenshots/compare.png) | ![results](docs/screenshots/results.png) |

## 3. Live mode: Neo4j + graphiti-core + a real LLM

In live mode, you paste free text (**Live Trace → + Add episode**). Graphiti extracts the facts and resolves the
entities with the LLM. ChronoGraph then decides on every conflict and stores its own `FACT` edges in Neo4j. Graphiti's
own invalidation flags stay in Neo4j for comparison.

0. **Docker Desktop needs WSL 2.** If Docker Desktop says *"Docker Desktop is unable to start"*, run this once in an
   **administrator** PowerShell, then reboot:
   ```powershell
   wsl --install
   ```
   After the reboot, start Docker Desktop and wait until it shows *Engine running*.
1. **Start Docker Desktop**, then run Neo4j 5.26 from the repository root (`start.ps1` does this for you):
   ```powershell
   copy .env.example .env          # then edit .env (step 2)
   docker compose up -d neo4j      # Neo4j Browser: http://localhost:7474
   ```
2. **Edit `.env`.** It is git-ignored. Never commit it.
   ```ini
   CHRONO_MODE=live
   NEO4J_PASSWORD=<choose a password of 8+ characters>   # docker compose uses it on first start
   LLM_PROVIDER=openai          # openai | gemini | anthropic | ollama
   OPENAI_API_KEY=sk-...        # or GOOGLE_API_KEY / ANTHROPIC_API_KEY
   LLM_MODEL=                   # optional, e.g. gpt-4o-mini, gemini-3.5-flash-lite
   ```
   - **Gemini:** set the model names explicitly. graphiti-core's defaults (`gemini-2.5-flash-lite`,
     `gemini-3-flash-preview`) are not served to new keys. Settings that were tested:
     `LLM_MODEL=gemini-3.5-flash-lite`, `LLM_SMALL_MODEL=gemini-3.5-flash-lite`, `EMBEDDING_MODEL=gemini-embedding-001`.
     The larger `gemini-3.8-flash` also works, but during testing it often returned *503 high demand*, and its
     retries took minutes per call.
   - **Anthropic** has no embedding API. Also set `OPENAI_API_KEY` or `GOOGLE_API_KEY`, which are used for embeddings.
   - **Ollama** (no key): set `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.1:8b`, `EMBEDDING_MODEL=nomic-embed-text` and
     `OLLAMA_BASE_URL=http://localhost:11434/v1`. Pull both models with `ollama pull …` first. Small local models often
     fail the structured-output prompts. When that happens, ChronoGraph falls back to its offline rules and the trace
     marks the step with `decided_by=fallback`.
3. **Install the live extras and start the backend:**
   ```powershell
   cd backend; uv sync --extra live; uv run python -m uvicorn app.main:app --port 8000
   ```
   The top bar shows `LIVE · Neo4j: connected · LLM: …`. If something is missing, the API still starts.
   `GET /api/health` → `live_problem` names the missing piece, and text ingest returns 503 with that reason.
3b. **Check the LLM side without Docker (optional).** This runs Graphiti's real extraction with your key on the
   demo paragraphs and answers the questions with an in-memory store:
   ```powershell
   cd backend; uv run python -m app.live_check
   ```
4. **Run the scripted live demo.** It posts four short news paragraphs about the fictional *Nimbus Robotics*: an
   appointment, revenue and board, a restatement, and a forum rumour. It then prints what Graphiti extracted, how
   ChronoGraph classified each fact, the LLM calls per step, and the answers of all three systems:
   ```powershell
   cd backend; uv run python -m app.live_demo
   ```
5. **Neo4j integration tests.** They are skipped automatically when no database is reachable:
   ```powershell
   cd backend; uv run python -m pytest -q -m neo4j
   ```

Each backend start in live mode clears ChronoGraph's own facts in Neo4j for its group. The reason is that the baselines
and the ablation replicas are rebuilt from the claims of the current session. Graphiti's own graph is kept.

## 4. Reproducing the results

```powershell
cd backend; uv run python -m app.eval.run_all --seeds 1 2 3 4 5
```
This writes `results/*.json`: main comparison, ablation, attack sweep, noise sweeps, sensitivity, calibration, error
analysis, scaling and F5. The full run takes about 15 s. Each file records its seeds, a timestamp and the git commit.
The **Results** tab charts the same files.

The last run on the development machine produced these overall accuracies (mean over seeds 1–5, synthetic world
with 60 companies):

| System | Overall accuracy | Conflict-handling LLM calls |
|---|---|---|
| ChronoGraph (F1–F5) | 0.948 ± 0.006 | 93 |
| Newest-wins (Graphiti-style) | 0.710 ± 0.004 | 1434 |
| Latest-document RAG | 0.715 ± 0.002 | 0 |
| ChronoGraph without F1 / F2 / F3 / F4 | 0.501 / 0.884 / 0.636 / 0.789 | 540 / 93 / 5 / 93 |

These values match the reference prototype exactly. `tests/test_regression_proto.py` checks this on seeds 1–5 and 7
(seed 7: 865/908 correct).

## 5. Tests and lint

```powershell
cd backend; uv run python -m pytest -q          # 126 passed with Neo4j running (the 4 Neo4j tests skip without it)
cd backend; uv run python -m ruff check .
cd frontend; npm run build                       # TypeScript type-check + production build
```
Pre-commit hooks run ruff and the offline test suite: `cd backend; uv run pre-commit install`. GitHub Actions runs the
same offline checks and the frontend build on every push (`.github/workflows/ci.yml`).

## 6. Project layout

```
backend/app/engine/   pure-Python rule engine (F1–F5, query, planner, baselines) – no I/O, no LLM, no Neo4j
backend/app/graph/    live mode: Neo4jStore, graphiti-core adapter, LiveLLM
backend/app/services/ workspace (engine + baselines), SSE broadcaster, answers, live wiring
backend/app/api/      FastAPI routers (/api/...)
backend/app/synth/    synthetic world generator (exact port of the prototype) and the Acme demo story
backend/app/eval/     metrics and experiments, CLI run_all
frontend/src/         React 18 + Vite + TypeScript + Tailwind; React Flow, Recharts, SSE
reference/            the prototype (ground truth for the regression test)
```

## 7. Known limitations

- Live mode was run end to end with Neo4j 5.26, graphiti-core 0.32.1 and Gemini `gemini-3.5-flash-lite`
  (`.\start.ps1 -LiveDemo`, about 2.5 min). ChronoGraph answered 4/4 demo questions; newest-wins answered 0/4.
  A free-tier Gemini key hits per-minute quotas: calls are retried with backoff, so a live question batch can take a
  few minutes.
- Small LLMs extract nondeterministically. Exact dates of incidental facts can vary between live runs, but the
  answers are decided by ChronoGraph's rules.
- Offline mode understands the question templates of SPEC §7.3 (current/as-of CEO, "before joining", board, HQ,
  revenue for a year). Other wording returns "unsupported question in offline mode".
- The F3 fallback gap uses the prototype's `+5000` on `yyyymmdd` keys, which in practice means "starts in a later
  calendar year". It is kept as is so that the results match the prototype (see PROGRESS.md, Phase 2).
