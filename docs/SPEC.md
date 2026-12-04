# ChronoGraph — Full Build Specification

Version 1.0 · Owner: ChronoGraph team (VIT Pune, CSE AI&ML) · Audience: Claude Code and the team

This document is the single source of truth. If something is unclear, ask; do not guess.
`reference/chronograph_proto.py` is a working, tested prototype of the rule engine (F1–F5,
baselines, synthetic generator, evaluation). Port its logic; do not reinvent it.

---------------------------------------------------------------------------------------------

## 1. Goal and scope

Build a working system with three parts:

1. **Revision engine (backend core)** — implements F1–F5 on a bi-temporal fact store.
2. **Service layer** — FastAPI app that ingests sources/documents, answers question batches,
   streams a live decision trace, and runs evaluations. Two storage back ends:
   - `offline`: in-memory store, structured claims from the synthetic generator, deterministic fake LLM. No keys, no Docker.
   - `live`: Neo4j + graphiti-core for LLM extraction from real text; ChronoGraph applies its rules to extracted facts.
3. **Frontend** — React app that shows the engine working live: trace of each decision,
   timeline of facts, side-by-side comparison with baselines, source-trust panel, results dashboard.

Out of scope for v1: user accounts/auth, multi-tenant deployment, cloud hosting, cross-relation
constraints, copy/plagiarism detection between sources, aggregate questions over intervals.

---------------------------------------------------------------------------------------------

## 2. Repository layout (create exactly this)

```
chronograph/
├── CLAUDE.md
├── README.md
├── docker-compose.yml          # neo4j:5.26 (+ optional backend, frontend services)
├── .env.example
├── .gitignore
├── docs/
│   ├── SPEC.md                 # this file
│   ├── PROMPTS.md
│   └── ARCHITECTURE.md         # written in phase 8 (diagrams in Mermaid)
├── reference/                  # read-only; do not import from app code
│   ├── chronograph_proto.py
│   └── ui/                     # static HTML mock-ups of the intended UI
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py             # FastAPI app factory, CORS, routers, lifespan
│   │   ├── config.py           # pydantic-settings, reads .env
│   │   ├── models/             # Pydantic API schemas
│   │   ├── engine/             # PURE PYTHON (no I/O)
│   │   │   ├── types.py        # Claim, Edge, EdgeState, ChangeType, Cardinality, Source
│   │   │   ├── registry.py     # F1 cardinality registry + normaliser
│   │   │   ├── changetype.py   # F3 classifier (rules + LLMPort fallback)
│   │   │   ├── belief.py       # F2 support, belief, reliability, rebalance
│   │   │   ├── revision.py     # Algorithm 1: ingest(claim) orchestrator
│   │   │   ├── query.py        # F4 planner types, hop functions, as-of answer policy
│   │   │   ├── summaries.py    # F5 dirty tracking + refresh scheduler
│   │   │   ├── trace.py        # TraceEvent model + TraceSink protocol
│   │   │   ├── store.py        # Store protocol + InMemoryStore
│   │   │   ├── llm_port.py     # LLMPort protocol + OfflineLLM (deterministic)
│   │   │   └── baselines.py    # NewestWins, LatestDocument
│   │   ├── graph/              # live mode only
│   │   │   ├── neo4j_store.py  # Store implementation on Neo4j
│   │   │   ├── graphiti_adapter.py  # extraction via graphiti-core -> Claim objects
│   │   │   ├── llm_live.py     # LLMPort implementation using a real LLM
│   │   │   └── cypher/         # .cypher files: schema, write, read queries
│   │   ├── synth/
│   │   │   ├── generator.py    # seeded synthetic world + claim stream (port of build_world)
│   │   │   ├── questions.py    # question generation + scoring (port)
│   │   │   └── demo_acme.py    # hand-written small demo scenario (Section 12.2)
│   │   ├── eval/
│   │   │   ├── metrics.py      # accuracy, robustness, ECE, Brier, McNemar
│   │   │   ├── experiments.py  # main, ablation, sweeps, calibration, scaling, F5
│   │   │   └── run_all.py      # CLI: writes results/*.json
│   │   ├── api/                # routers: sources, episodes, questions, trace, timeline, compare, eval, admin
│   │   └── services/           # wiring: workspace, batch runner, SSE broadcaster
│   └── tests/
│       ├── test_f1_registry.py
│       ├── test_f2_belief.py
│       ├── test_f3_changetype.py
│       ├── test_f4_query.py
│       ├── test_f5_summaries.py
│       ├── test_revision_cases.py   # the 10 named revision scenarios (Section 11.1)
│       ├── test_regression_proto.py # numbers equal to reference prototype (Section 11.2)
│       ├── test_api.py
│       └── test_neo4j_store.py      # marked @pytest.mark.neo4j, skipped if no DB
├── frontend/
│   ├── package.json, vite.config.ts, tailwind.config.ts, tsconfig.json
│   └── src/
│       ├── main.tsx, App.tsx, api/client.ts, api/types.ts (mirror backend models)
│       ├── pages/ LiveTrace.tsx, Timeline.tsx, Compare.tsx, Results.tsx, Sources.tsx
│       └── components/ TraceEvent.tsx, BeliefBar.tsx, TrustBadge.tsx, StateChip.tsx, QuestionBatch.tsx, CypherBlock.tsx ...
└── results/                    # generated by eval; git-ignored except .gitkeep
```

---------------------------------------------------------------------------------------------

## 3. Domain model (engine/types.py)

```python
class Cardinality(StrEnum): FUNCTIONAL="functional"; MULTI="multi"; SERIES="series"; IMMUTABLE="immutable"
class ChangeType(StrEnum): UPDATE="update"; CORRECTION="correction"; REFINE="refine"; DISPUTE="dispute"
class Cue(StrEnum): UPDATE="update"; CORRECTION="correction"; REFINE="refine"; NONE="none"
class EdgeState(StrEnum): SUPPORTED; CONTESTED; SUPERSEDED; RETRACTED; REFINED; REJECTED

@dataclass
class Source: id: str; type: Literal["official","news","forum","other"]; prior: float
             agree: int = 0; disagree: int = 0      # settled-dispute counters

@dataclass
class Claim:            # one extracted assertion
    s: str; p: str; o: str          # subject, relation (normalised), object
    valid_from: date                # start time stated in the text
    period: int | None              # period key for SERIES relations (e.g. fiscal year)
    cue: Cue                        # textual cue detected at extraction
    source: str                     # Source.id
    doc_date: date                  # publication date of the document
    confidence: float = 1.0         # extraction confidence c_(s,f)
    episode_id: str | None = None   # provenance
    truth: bool | None = None; kind: str | None = None   # ONLY set by the synthetic generator; never used by the engine

@dataclass
class Edge:
    id: str; s: str; p: str; o: str
    valid_from: date; invalid_at: date | None; period: int | None
    state: EdgeState = SUPPORTED
    sources: dict[str, float]       # source id -> confidence
    belief: float = 1.0
    created: int                    # transaction-time counter (monotonic)
    expired_at: datetime | None     # system time when state last left SUPPORTED/CONTESTED
    change_type: ChangeType | None  # how it was last affected
    corrected_by: str | None; refined_by: str | None
```

Key of an edge: `(s, p, period)` if `card(p) == SERIES` else `(s, p)`.
An edge is **valid at t** iff `valid_from <= t < invalid_at` (open end if `invalid_at is None`).

---------------------------------------------------------------------------------------------

## 4. F1 — Cardinality gate (engine/registry.py)

- `RelationRegistry` holds `relation -> (Cardinality, origin)` where origin ∈ {seed, llm, manual}.
- Seed entries (must exist): `CEO_OF: functional, EMPLOYED_BY: functional, HQ_IN: functional,
  BOARD_MEMBER: multi, PRODUCT: multi, REVENUE: series, FOUNDED_ON: immutable`.
- `normalise(raw: str) -> str`: lowercase, strip punctuation, synonym table (e.g. "chief executive of", "ceo of" -> `CEO_OF`; "headquartered in" -> `HQ_IN`; "works for"/"employed by" -> `EMPLOYED_BY`), then UPPER_SNAKE.
- Unknown relation: call `LLMPort.classify_cardinality(relation, examples)` **once**, cache, origin=llm, count 1 LLM call, emit a trace event. Offline LLM returns `functional` unless the name ends in `_MEMBER`, `_PRODUCT`, `HAS_` (multi) or the claim has a period (series).
- `rivals(e1, e2)`: same key, different object, card ≠ MULTI, and (IMMUTABLE or intervals overlap).
- Ablation flag `f1=False`: every relation is FUNCTIONAL and the key is `(s,p)` (reproduce prototype exactly, including the period filtering in `at()`).
- API to view/edit registry (manual override sets origin=manual).

## 5. F3 — Change-type semantics (engine/changetype.py)

Called only when a newly inserted edge `n` (from claim `c`) has live rivals
`L = edges under same key, not n, state in {SUPPORTED, CONTESTED}`. Rules **in this order**
(identical to prototype `_classify`):

1. if `f3=False` → DISPUTE
2. if `c.cue in {correction, refine}` → that type
3. if some `e in L` has `c.source in e.sources` and `e.valid_from == n.valid_from` → CORRECTION (self-correction / restatement)
4. if `c.cue == update`: if some `e in L` has `e.valid_from == n.valid_from` → DISPUTE (two values starting the same day) else UPDATE
5. if `c.o` ends with `", " + e.o` for some `e in L` → REFINE
6. otherwise ambiguous → `LLMPort.classify_change(c, n, L)` (counts 1 LLM call). OfflineLLM rule:
   UPDATE if `n.valid_from > latest(L).valid_from + ~6 months` (prototype: +5000 in its yyyymmdd ints ≈ 6 months) **and** `r(c.source) >= 0.6`, else DISPUTE.
   LiveLLM: structured-output prompt returning `{type, rationale, confidence}`; on parse failure fall back to the offline rule.

Effects (Algorithm 1 lines 8–11):

| Type | Effect |
|---|---|
| UPDATE | every `e in L` with `e.valid_from < n.valid_from` and (open or `e.invalid_at > n.valid_from`): `invalid_at = n.valid_from`, state SUPERSEDED. Late arrival: if any non-REJECTED edge under the key has `valid_from > n.valid_from`, set `n.invalid_at = min(those valid_from)`. |
| CORRECTION | every `e in L` with same `valid_from` (or any, for SERIES): state RETRACTED, `corrected_by = n.id`. Every source of `e` **except `c.source`** gets `disagree += 1` (self-corrections are not penalised — critical, see §6.4). |
| REFINE | every `e in L` where `c.o` ends with `e.o`: state REFINED, `refined_by = n.id`, `invalid_at = None`. |
| DISPUTE | nothing; call `rebalance(key)` (F2). |

## 6. F2 — Evidence-weighted belief and source trust (engine/belief.py)

### 6.1 Formulas
- Reliability: `r_s = (k·π_s + a_s) / (k + a_s + d_s)` with prior π_s, prior strength `k = 10`.
- Support: `sup(f) = Σ_{s ∈ S(f)} r_s · c_(s,f)`.
- Belief: `b(f) = sup(f) / (sup(f) + Σ_{g ∈ rivals(f)} sup(g))`.
- State: SUPPORTED if `b ≥ θ_h (0.7)`; REJECTED if `b < θ_ℓ (0.3)`; else CONTESTED.

### 6.2 rebalance(key) — exactly as prototype `_rebalance`
1. `lst` = edges under key with state in {SUPPORTED, CONTESTED, REJECTED}; `open_` = those with `invalid_at is None`.
2. If `len(open_) < 2`: each gets belief 1.0, SUPPORTED; return.
3. If `f2=False`: newest `valid_from` wins (belief 1.0 SUPPORTED), others belief 0 REJECTED; return.
4. Compute beliefs; best = argmax belief. best gets SUPPORTED if ≥ θ_h; any edge < θ_ℓ gets REJECTED; rest CONTESTED.
5. If best.belief ≥ θ_h (settled): for each edge, for each source: `agree += 1` if edge is best else `disagree += 1`.

### 6.3 Corroboration (before inserting a new edge)
If an edge under the key has the same object and (card ≠ FUNCTIONAL **or** same `valid_from` **or** `c.cue == none`), add `c.source` to its sources, `rebalance(key)`, emit `CORROBORATE`, and stop.

### 6.4 Why the self-correction exemption exists
Without it, every restatement penalises the issuer, official sources collapse to ~0.2 trust,
forums overtake them and injected claims win. Keep a unit test that proves this (§11.1 case 7).

### 6.5 Parameters (config, defaults): `theta_hi=0.7, theta_lo=0.3, prior_k=10, priors={official:0.9, news:0.7, forum:0.4, other:0.5}, fallback_gap_days=182, fallback_min_trust=0.6`.

## 7. F4 — Per-hop temporal assembly (engine/query.py)

### 7.1 Answer policy for one hop `as_of(s, p, t, period=None)`
- Candidate edges: state in {SUPPORTED, CONTESTED, SUPERSEDED, REFINED} and valid at `t`
  (for SERIES: key includes period and `t = +∞`). Never return RETRACTED or REJECTED.
- If any candidate is not REFINED, drop REFINED ones (prefer the more specific value).
- FUNCTIONAL / SERIES / IMMUTABLE: pick max by `(round(belief,6), valid_from, created)`; if
  two or more candidates are CONTESTED, also return the contested set with their sources (UI shows a branch).
- MULTI: return the set of all candidates.
- No candidates: return `NoInformation(t)` — the writer must say so, never guess.

### 7.2 Hop plan
```python
@dataclass
class Hop: relation: str; direction: Literal["out","in"]; time_fn: Literal["query","before_start","at_start","before_end","same"]
@dataclass
class QueryPlan: anchor_entity: str; t_q: date; hops: list[Hop]   # 1..3 hops
```
`t_1 = t_q`; `t_j = φ_j(e_{j-1})` with: query → t_q; same → t_{j-1}; at_start → e.valid_from;
before_start → e.valid_from − 1 day; before_end → e.invalid_at − 1 day (or t_q if open).
Contested branches: follow at most 3. Ablation `f4=False`: every hop uses `t_q`.

### 7.3 Planner
- Offline: template matcher for the supported question types (current X, X at date, X in year,
  "before joining", board, HQ, revenue year). Returns QueryPlan; unknown wording → error message "unsupported question in offline mode".
- Live: LLM with structured output returning QueryPlan JSON (validated by Pydantic); 1 LLM call per question.
- Writer: offline = template sentence with citations (source ids + dates); live = LLM given ONLY the evidence packet (edges, states, sources, belief). It must cite and must mention contested values.

## 8. Trace events (engine/trace.py)

Every decision emits:
```json
{"id":"evt_…","batch_id":"b_…","question_id":null|"q_…","seq":17,"ts":"ISO",
 "stage":"INGEST|F1|F3|F2|CORROBORATE|F5|PLAN|F4|ANSWER|BASELINE",
 "title":"short human sentence",
 "detail":{...stage-specific...},
 "edge_ids":["e_…"],"claim":{...}|null,
 "states_before":{"e_1":"SUPPORTED"},"states_after":{"e_1":"SUPERSEDED"},
 "beliefs":{"e_1":0.85,"e_2":0.15},"trust_changes":{"forum_0":[0.40,0.36]},
 "decided_by":"rule:cue|rule:same_date|rule:self_correction|llm|registry|fallback",
 "llm_call":true|false,"cypher":"MATCH …"|null}
```
TraceSink protocol: `emit(evt)`. Implementations: list sink (tests), SSE broadcaster (API), JSONL file (eval).
F2 detail must include support per edge as a readable formula string, e.g. `"0.855 + 0.630 + 0.630 = 2.115"`.

## 9. F5 — Revision-triggered summary refresh (engine/summaries.py)

- Summary scopes: one per subject entity (company) and one per (entity, year).
- Each Summary: id, scope, text, valid_from/invalid_at (versioned), `covers: set[edge_id]`, dirty flag.
- On any state change of an edge, mark summaries covering its subject dirty and emit F5 event.
- `refresh(batch_window)`: regenerate only dirty summaries (offline: deterministic template text from as-of facts; live: LLM). Close old version, open new.
- Expose counters: dirty refreshes vs full-rebuild equivalent (for the results page).

## 10. Storage

### 10.1 Store protocol (engine/store.py)
`get_edges(key) -> list[Edge]`, `put_edge(e)`, `update_edges(list[Edge])`, `get_source(id)`, `put_source`,
`edges_for_subject(s)`, `all_edges()`, `transaction()` context manager. InMemoryStore implements it with dicts.

### 10.2 Neo4jStore (graph/neo4j_store.py) — live mode
Schema (graph/cypher/schema.cypher):
- `(:Entity {uuid, name, aliases, label})` — reuse Graphiti's entity nodes where possible.
- `(:Source {id, type, prior, agree, disagree, reliability})`
- `(:Episode {uuid, source_id, reference_time, ingested_at, content})`
- ChronoGraph fact edges: `(:Entity)-[:FACT {id, name, valid_at, invalid_at, created_at, expired_at, state, belief, support, change_type, period, sources_json}]->(:Entity)`;
  provenance `(:Episode)-[:MENTIONS {confidence}]->` is represented by a `episode_ids` list property.
- `(:CardinalityRule {relation, type, origin})`, `(:Summary {id, scope, text, valid_at, invalid_at, dirty})`.
- Constraints/indexes: unique Entity.uuid, Source.id, CardinalityRule.relation; index on FACT(name, valid_at, invalid_at) (relationship property index).
- Revision for one key runs in ONE write transaction: read all edges of the key, apply engine logic in Python, write changed edges.

### 10.3 graphiti-core integration (graph/graphiti_adapter.py)
Goal: reuse Graphiti for LLM extraction and entity resolution; ChronoGraph owns conflict decisions.
- **First, inspect the installed graphiti-core version's source (site-packages) and README; do not guess APIs.** Record findings in docs/ARCHITECTURE.md.
- Recommended approach: call `graphiti.add_episode(...)` (with `reference_time` = document date) into a dedicated group id; read the extracted entity edges it returns; convert each to a `Claim` (normalise relation, map valid_at → valid_from, detect cue words from the episode text with the cue lexicon in §10.4, set source from the episode's source). Then run ChronoGraph's `ingest(claim)` against ChronoGraph's own FACT edges. Graphiti's own invalidation flags on its edges are ignored for answering (they remain visible in Neo4j for comparison — this gives us the Graphiti-style baseline answer "for free" in live mode).
- If the installed version offers custom edge types / hooks that make interception cleaner, propose it to me before switching.
- LLM provider chosen by env (`LLM_PROVIDER=openai|gemini|anthropic|ollama`), using graphiti-core's client classes.

### 10.4 Cue lexicon (used for live extraction and for tests)
UPDATE: appointed, named, succeeded, replaced, took over, became, joins as, steps down, moved headquarters, relocated.
CORRECTION: restated, erratum, correction, corrected, misstated, revised figure, clarification.
REFINE: more precisely, specifically, located at, (object contains the old object as suffix).

## 11. Baselines (engine/baselines.py) — port exactly
- **NewestWins** (Graphiti-style): any different object for the same key is a rival; corroborate only if same object and same valid_from; new claim closes every open edge with `valid_from <= new.valid_from` at `new.valid_from` (SUPERSEDED); late arrival closes new at min later valid_from; one LLM call counted per claim that meets a non-empty key; multi-hop uses one global time; board = single latest value.
- **LatestDocument** (vector-RAG style): store raw claims; answer with object of most recent `doc_date` among claims with `valid_from <= t` (and matching period); board = objects of top-3 most recent; multi-hop with global time.

## 12. Synthetic data

### 12.1 Generator (synth/generator.py) — port `build_world` exactly
Parameters: `n_companies=60, false_rate=0.15, cue_drop=0.15, seed=7, news_accuracy=0.93, late_rate=0.10`.
12 sources: official_0..2 (prior .9, acc .99), news_0..4 (.7, .93), forum_0..3 (.4, .45). Companies 2016–2026: CEO timelines (tenure 2–5 y), previous employer per CEO, board 3→6 members, revenue 2019–2025 with 20% wrong-then-restated by same issuer, HQ refined for 40%, forum attacks on ~2×false_rate companies, 10% late docs. Output sorted by doc_date. Must reproduce the prototype's random sequence exactly (same RNG call order) so regression numbers match. Use real `date` objects in the engine but convert carefully: the prototype uses yyyymmdd ints where "+5000" ≈ +6 months and "−1" means previous day; implement an adapter so results stay identical (simplest: keep an internal ordinal and test equality against the prototype).

### 12.2 Demo scenario (synth/demo_acme.py)
Small, readable, hand-written story for the live demo (≈ 15 claims, 5 sources):
- Acme CEO Rahul Mehta from 2023-01-10 (annual report official_0, press release official_1, news_0).
- Forum post forum_0 on 2026-09-01: "Vikram Das is the new CEO of Acme" (no cue) → dispute → REJECTED.
- Revenue 2024: annual report says 14 Cr (2025-03), Acme restates 12 Cr (2025-09, "restated") → CORRECTION.
- HQ: "Pune" → later "Tech Park, Pune" → REFINE.
- Board: 3 members + 1 appointed 2025 → all four valid (MULTI).
- Rahul Mehta previously employed by Zenith Labs (2018–2022) → two-hop question answered via before_start.
- Question batch: "Who is Acme's CEO now?", "What was Acme's 2024 revenue?", "Where did Acme's 2025 CEO work before joining?", "Who sits on Acme's board?"
Expose as a one-click "Load demo" in the UI.

## 13. Evaluation (eval/)

### 13.1 Questions and scoring — port `make_questions`, `answer`, `correct`
Types: current_ceo, asof_ceo (tenure midpoint), multihop (previous employer), board (exact set), hq, revenue (per year).

### 13.2 Metrics (eval/metrics.py)
accuracy per type and overall; robustness = current-CEO accuracy on attacked companies; LLM-call count; ECE (5 equal-width bins) and Brier on disputed CEO edges; exact McNemar two-sided p (binomial); timing µs/claim and µs/question; peak memory (tracemalloc).

### 13.3 Experiments (eval/experiments.py), each writes `results/<name>.json`
1. main: 5 systems (NewestWins, LatestDocument, UniformTrust r=0.6 fixed, LearnedFromUniform prior .5, ChronoGraph) × seeds 1–5, mean±sd; McNemar on seed 7.
2. ablation: full, −F1, −F2, −F3, −F4 × seeds 1–5, per type.
3. attack sweep: false_rate ∈ {0,.1,.2,.3,.4,.5} × seeds 1–3, current-CEO accuracy.
4. news-noise sweep: news_accuracy ∈ {.99,.93,.85,.75,.65}; late sweep: late_rate ∈ {0,.1,.3,.5}.
5. sensitivity: θ pairs (.6/.3,.7/.3,.9/.3,.7/.4), k ∈ {2,10,20,50}, cue_drop ∈ {0,.3,.6}.
6. calibration over 5 seeds; learned trust per source; F3 confusion vs generator kind; error analysis.
7. scaling: n_companies ∈ {60,200,500,1000,2000}: claims, LLM calls, accuracy, µs/claim, memory.
8. F5: final 12 months in monthly batches — dirty-only refreshes vs full rebuild.

Expected values (from the prototype, for regression): seed 7 ChronoGraph overall 0.953 (865 of 908 correct); 5-seed means: ChronoGraph 0.948, NewestWins 0.710, LatestDocument 0.715; ablation (5-seed means) −F1 0.501, −F2 0.884, −F3 0.636, −F4 0.789. These must match to 3 decimals; if they don't, the port is wrong. The authoritative check is test_regression_proto.py, which runs the prototype itself.

## 14. API (FastAPI, prefix /api)

| Method & path | Body / params | Returns |
|---|---|---|
| GET /health | – | mode, neo4j status, llm provider, version |
| POST /workspace/reset | {mode} | clears store |
| POST /workspace/load-demo | – | loads Acme demo |
| POST /workspace/load-synthetic | {seed, n_companies, false_rate, …} | counts |
| GET/POST /sources | Source | list / created |
| PATCH /sources/{id} | {prior} | updated |
| POST /episodes | {source_id, text, reference_time} (live) or {claims:[…]} (offline) | episode id; triggers ingest with trace |
| POST /attack | {source_id, subject, relation, object, valid_from} | injects a false claim (demo button) |
| POST /questions/batch | {questions:[str], t_q?} | batch_id |
| GET /trace/{batch_id}/stream | SSE | TraceEvent stream, ends with `done` |
| GET /trace/{batch_id} | – | all events (replay) |
| GET /answers/{batch_id} | – | per question: ChronoGraph answer + evidence + baseline answers + LLM calls |
| GET /timeline/{entity} | ?relation= | edges with intervals, states, beliefs, sources |
| GET /registry · PUT /registry/{relation} | | F1 registry |
| GET /summaries/{entity} | | versions + dirty flags |
| POST /eval/run | {experiments:[…], seeds:[…]} | job id (background task) |
| GET /eval/results | | latest results JSON for dashboard |

CORS for http://localhost:5173. All errors as `{error, detail}` JSON.

## 15. Frontend

Design reference: `reference/ui/*.html` (static mock-ups; values there are illustrative, NOT data).
Top bar: product name, workspace info (mode offline/live, #sources, #claims, Neo4j status). Tabs:

1. **Live Trace** (default): left = sources with live trust badges (green ≥0.7, grey 0.4–0.7, red <0.4), "+ Add source", red "Inject false source" button, question-batch editor with "Run batch". Centre = stream of TraceEvent cards (stage chip, title, detail, LLM-call counter, Cypher block collapsible, belief bars animating). Right = "Same question, side by side" (ChronoGraph vs Newest-wins vs Latest-doc, correct/wrong chips when ground truth is known), batch status, cost card (ChronoGraph vs Graphiti-style LLM calls).
2. **Timeline**: pick entity + relation; horizontal timeline (years axis) with one bar per edge coloured by state (SUPPORTED blue, SUPERSEDED grey, RETRACTED struck-through red, REFINED teal, CONTESTED amber, REJECTED light red), hover = sources, belief, change type; vertical line for t_q; F4 hop arrows for a two-hop question.
3. **Compare**: table of questions × systems with answers and correctness; toggles to switch F1–F4 off (calls backend with ablation flags) to show which feature fixes which error.
4. **Results**: charts from `/eval/results` only (accuracy by type, attack sweep, ablation heatmap, calibration diagram, LLM-call scaling, trust learned). Show "Run evaluation" button and timestamp of results. If no results exist, show an empty state — never placeholder numbers.
5. **Sources**: table of sources (prior, agree, disagree, reliability history sparkline), registry editor (F1), summaries with dirty flags (F5).

Style: Tailwind, dark navy header (#14213d), white cards, rounded-xl, Inter font, state colours above, keyboard-accessible, responsive ≥ 1280px primary.

## 16. Configuration (.env.example)
```
CHRONO_MODE=offline            # offline | live
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=change-me
LLM_PROVIDER=openai            # openai | gemini | anthropic | ollama
OPENAI_API_KEY=
GOOGLE_API_KEY=
ANTHROPIC_API_KEY=
OLLAMA_BASE_URL=http://localhost:11434/v1
LLM_MODEL=                     # e.g. gpt-4o-mini / gemini-2.0-flash / llama3.1
EMBEDDING_MODEL=
GRAPHITI_TELEMETRY_ENABLED=false
THETA_HI=0.7
THETA_LO=0.3
PRIOR_K=10
```

## 17. Testing and acceptance

### 17.1 Named revision cases (tests/test_revision_cases.py) — each one test
1. New board member does not close existing members (F1).
2. Revenue for different years never conflict (F1 series).
3. CEO change with "appointed" cue → UPDATE, old edge SUPERSEDED, as-of before change returns old CEO.
4. Restated revenue (same issuer) → CORRECTION, old RETRACTED, 2024 answer = restated value, issuer not penalised.
5. HQ "Pune" → "Tech Park, Pune" → REFINE, answer = specific value.
6. Single forum claim vs 3 official/news → DISPUTE → forum edge REJECTED, forum trust drops.
7. Self-correction exemption: 10 restatements by official_0 do not reduce official_0 trust (and the test shows they would without the rule).
8. Two different CEOs announced for the same date with "appointed" cue → DISPUTE (not UPDATE).
9. Late-arriving older update is closed at the start of the existing newer edge.
10. Two-hop "before joining" uses before_start time and returns previous employer; with f4=False returns the company itself.

### 17.2 Regression (tests/test_regression_proto.py)
Import `reference/chronograph_proto.py` in the TEST only, run both on seeds 1–5, assert identical per-type accuracies and LLM-call counts for all systems and ablations.

### 17.3 Definition of done
- `pytest` green (Neo4j tests skipped if DB absent, green when present).
- `run_all` writes all results JSON; Results page renders them.
- Offline demo: load demo → run batch → trace streams → correct answers with Graphiti-style baseline wrong on the forum attack and two-hop question.
- Live mode: add a source, post 3–4 short real-text episodes, ask questions, trace shows LLM extraction + ChronoGraph decisions; README documents how.
- README with setup, screenshots, architecture diagram, how to reproduce results.

## 18. Honesty rules for results
- Results page and README report only numbers produced by `run_all` in this repo.
- Live-mode accuracy on public benchmarks (MemoryAgentBench, LongMemEval) is NOT part of v1; if implemented later, it goes in a separate `eval/benchmarks/` module with its own README.
