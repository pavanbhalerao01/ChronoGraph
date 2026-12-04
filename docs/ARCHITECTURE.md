# ChronoGraph architecture

This document explains how the code is organised and why. For the rules themselves, see [SPEC.md](SPEC.md). For setup,
see the [README](../README.md).

## 1. Components

```mermaid
flowchart LR
  subgraph UI["frontend (React 18 + Vite)"]
    LT[Live Trace] --- TL[Timeline] --- CMP[Compare] --- RES[Results] --- SRC[Sources]
  end
  subgraph API["backend/app/api (FastAPI)"]
    R1[/sources, episodes, attack/] --- R2[/questions, compare, explain/] --- R3[/trace SSE/] --- R4[/timeline, summaries/] --- R5[/eval/]
  end
  subgraph SVC["backend/app/services"]
    WS[Workspace<br/>engine + NewestWins + LatestDocument + claim log]
    BC[Broadcaster<br/>paced SSE, Last-Event-ID resume]
    LIVE[LiveService<br/>CHRONO_MODE=live only]
  end
  subgraph ENG["backend/app/engine (pure Python, deterministic)"]
    REV[revision.py<br/>Algorithm 1] --> F1[registry.py F1]
    REV --> F3[changetype.py F3]
    REV --> F2[belief.py F2]
    REV --> F5[summaries.py F5]
    Q[query.py F4 + planner.py] --> REV
    PORT[(LLMPort)]
    STORE[(Store protocol)]
  end
  subgraph LIVEG["backend/app/graph (live mode)"]
    N4S[Neo4jStore] --> NEO[(Neo4j 5.26)]
    GA[GraphitiAdapter] --> GR[graphiti-core] --> NEO
    LLLM[LiveLLM] --> LLMAPI[(OpenAI / Gemini / Anthropic / Ollama)]
    GR --> LLMAPI
  end
  UI -- REST + EventSource --> API --> SVC --> ENG
  LIVE --> GA
  STORE -. offline .-> MEM[InMemoryStore]
  STORE -. live .-> N4S
  PORT -. offline .-> OFF[OfflineLLM rules]
  PORT -. live .-> LLLM
```

**Why the engine is pure.** All conflict decisions are made in `backend/app/engine/`. This code never imports Neo4j,
graphiti-core, FastAPI or an LLM client (`tests/test_engine_purity.py` checks this). It reaches storage only through
the `Store` protocol and language models only through `LLMPort`. This has three effects:

- The regression test can compare the port with the reference prototype bit for bit.
- Every rule can be tested without a network or a database.
- Offline mode is the same engine with an in-memory store and the deterministic `OfflineLLM`.

**Why there is one Workspace.** The UI compares three systems on the same claims. Every ingest goes to the
ChronoGraph engine and to both baselines, and the claims are recorded in a log. When a feature is switched off,
`Workspace.engine_for(flags)` replays that log into a replica engine with the feature disabled. The replica is cached
per workspace version. The Workspace is the only app-level mutable state (CLAUDE.md conventions).

**Why traces are paced.** The engine emits `TraceEvent`s synchronously into a list sink. The Broadcaster then
re-publishes them to SSE subscribers with a small delay, so the UI can animate the steps. Batches are replayable. A
client that reconnects sends `Last-Event-ID` (or `?after=`) and receives only the events it missed.

## 2. Data model

```mermaid
erDiagram
  Entity ||--o{ FACT : "subject"
  Entity ||--o{ FACT : "object"
  Source ||--o{ FACT : "supports (sources_json)"
  Episode ||--o{ FACT : "mentions (episode_ids)"
  CardinalityRule ||--o{ FACT : "classifies relation"
  Summary }o--|| Entity : "scope (entity, year)"

  Entity { string uuid string name string group_id }
  FACT {
    string id
    string name "relation, e.g. CEO_OF"
    string key_json "(s, p) or (s, p, period)"
    int valid_at "yyyymmdd time key"
    int invalid_at
    int created_at "transaction-time counter"
    string state "SUPPORTED CONTESTED SUPERSEDED RETRACTED REFINED REJECTED"
    float belief
    string change_type "update correction refine dispute"
    int period
    string sources_json "source id -> confidence"
    list episode_ids
  }
  Source { string id string type float prior int agree int disagree }
  CardinalityRule { string relation string type string origin "seed llm manual" }
  Summary { string id string scope string text bool dirty }
```

- **Time.** The engine uses integer `yyyymmdd` keys (`engine/timeutil.py`). The prototype's arithmetic, such as
  `+5000` for "a later year" and `-1` for "the previous day", only stays identical on such keys. The API converts the
  keys to and from ISO-8601.
- **The key decides who competes (F1).** A functional relation is keyed by `(s, p)`, so all its values compete. A
  series relation is keyed by `(s, p, period)`. Multi-valued edges never become rivals.
- **Bi-temporal.** `valid_at` / `invalid_at` record when the fact holds in the world. `created_at` / `expired_at`
  record when the system learned it or retracted it.
- **Graphiti's graph and ChronoGraph's graph live side by side.** Graphiti writes `:Entity`, `:Episodic` and
  `RELATES_TO` edges, and those edges carry Graphiti's own newest-wins invalidation. ChronoGraph writes `FACT`
  relationships between the same `:Entity` nodes, matched by name. It creates `:ChronoEntity` nodes only for
  entities that Graphiti never saw. Graphiti's searches expect an embedding on every `:Entity`, so ChronoGraph does
  not add `:Entity` nodes itself.

## 3. Revision of one claim (Algorithm 1)

```mermaid
sequenceDiagram
  autonumber
  participant API as API / Workspace
  participant E as ChronoEngine
  participant S as Store (one transaction per key)
  participant L as LLMPort
  participant T as Tracer → SSE
  API->>E: ingest(claim)
  E->>T: INGEST
  E->>E: F1 cardinality (registry, or 1 cached LLM call for an unknown relation)
  E->>T: F1 (key)
  E->>S: BEGIN; get_edges(key)
  alt same object already stored
    E->>E: corroborate (add source, recompute belief)
    E->>T: CORROBORATE
  else new value
    E->>S: put_edge(new)
    alt MULTI relation or no live rival
      E->>T: F1 "no competition"
    else rivals exist
      E->>E: F3 rules: ablation → cue → self-correction → same date → suffix
      opt no rule fires
        E->>L: classify_change(claim, new, live, r(source))
      end
      E->>T: F3 update / correction / refine / dispute
      alt dispute
        E->>E: F2 support → belief → SUPPORTED / CONTESTED / REJECTED, trust votes
        E->>T: F2 (beliefs, trust changes)
      else update / correction / refine
        E->>E: close, retract or refine the live edges
      end
    end
  end
  E->>T: F5 summaries marked dirty
  E->>S: update_edges(all edges of key); COMMIT
```

The engine changes edges in place and depends on object identity (`e is new`) within one key. `Neo4jStore` therefore
keeps an identity map for the duration of the transaction. Each key is loaded once, and every edge of a touched key is
written back in the same write transaction on commit. Beliefs can change without a state change, so all edges of the
key are written, not just the ones whose state changed. If anything raises, the transaction rolls back.

Answering (F4) runs `plan → execute → write`. `QueryPlan` holds a list of hops. Each hop has a `time_fn`: `query`,
`same`, `at_start`, `before_start` or `before_end`. `execute` evaluates each hop at the time that its `time_fn` gives
relative to the edge chosen by the previous hop. If an earlier hop's value is contested, `execute` branches into at
most three alternatives. The writer receives only the evidence packet: the chosen edges, their states, sources and
beliefs, and the contested alternatives.

## 4. graphiti-core integration (installed version inspected, not guessed)

These notes come from reading the installed **graphiti-core 0.32.1** in site-packages (with the `anthropic` and
`google-genai` extras) and **neo4j driver 6.4.1**:

- `Graphiti(uri, user, password, llm_client=None, embedder=None, cross_encoder=None, …)`;
  `await graphiti.build_indices_and_constraints()`.
- `await graphiti.add_episode(name, episode_body, source_description, reference_time, source=EpisodeType.text,
  group_id=…, custom_extraction_instructions=…)` returns `AddEpisodeResults` with `episode`, `nodes: list[EntityNode]`,
  `edges: list[EntityEdge]`, …
- `EntityEdge` fields used: `uuid, source_node_uuid, target_node_uuid, name, fact, valid_at, invalid_at, expired_at,
  episodes`. `EntityNode` fields used: `uuid, name`.
- LLM clients (`LLMConfig(api_key, model, base_url, small_model)`): `OpenAIClient`, `GeminiClient`, `AnthropicClient`,
  `OpenAIGenericClient` (OpenAI-compatible servers such as Ollama). All of them expose
  `async generate_response(messages, response_model=PydanticModel)`.
- Embedders: `OpenAIEmbedder` and `GeminiEmbedder`. Anthropic has none, so ChronoGraph borrows the OpenAI or Gemini
  embedder. Rerankers: `OpenAIRerankerClient` and `GeminiRerankerClient`.
- Telemetry is controlled by `GRAPHITI_TELEMETRY_ENABLED`. ChronoGraph sets it to `false` by default.

**How it is used** (`graph/graphiti_adapter.py`):

1. `add_episode` is called with `reference_time` set to the document date, into one `group_id`. The
   `custom_extraction_instructions` steer Graphiti toward the canonical relation names. No custom edge-type hooks are
   needed, so nothing in Graphiti's pipeline is replaced.
2. For each returned `EntityEdge` that belongs to this episode:
   - **Relation.** `registry.canonical()` maps the relation phrase to the canonical relation and the canonical
     direction. For example, "Rahul IS_CEO_OF Acme" becomes `(Acme, CEO_OF, Rahul)`.
   - **Time.** `valid_at` becomes the claim's start date. If `valid_at` is missing, the document date is used.
   - **Period.** Series relations get their period from the year in the fact text.
   - **Cue.** The cue comes from the SPEC §10.4 lexicon, matched on the fact sentence first and then on the episode
     text. A correction cue beats a refine cue, which beats an update cue.
   - **Confidence.** Confidence is 0.6 when the sentence hedges ("reportedly", "rumour", …) and 1.0 otherwise.
3. The claims go through the normal `Workspace.ingest`, so live mode shows exactly the same trace stages as offline
   mode. An extra INGEST event lists Graphiti's raw facts, including Graphiti's own `invalid_at` / `expired_at` for
   comparison.
4. LLM calls are counted by wrapping `generate_response` on each client: Graphiti extraction is counted separately
   from ChronoGraph's own F1/F3 and planner/writer calls.

**LiveLLM** (`graph/llm_live.py`) implements `LLMPort` with structured Pydantic outputs on its own graphiti client.
The engine is synchronous, so the async client runs on a private event-loop thread. If a call fails or its output
does not validate, LiveLLM uses the offline rule instead and records `decided_by="fallback"` in the trace. A model can
never turn a claim from a source below the trust floor into an *update*.

## 5. Modes and failure behaviour

| Situation | Behaviour |
|---|---|
| `CHRONO_MODE=offline` (default) | In-memory store and OfflineLLM. All features and all UI views work. |
| Live mode, Neo4j unreachable | The API starts. `/api/health` returns `neo4j: unavailable: …` and `live_problem`. Structured claims still work in memory. Text ingest returns 503 with the reason. |
| Live mode, API key missing | Neo4j is used and the engine uses the offline rules. Text ingest returns 503 and names the missing variable. |
| The LLM returns invalid JSON or times out | The offline rule is used for that decision and the trace shows `decided_by=fallback`. |
