# ChronoGraph: project report

**A temporal GraphRAG system that settles conflicting facts with evidence, not recency**

EDI Semester 7 project. This report collects what was built, how it was evaluated, and what the results were, as
source material for the presentation. Each `##` section maps to roughly one slide. Every number here comes from code
that ran on the development machine on 2026-12-04/05. The sources are the `results/*.json` files, written by
`app.eval.run_all` with seeds 1–5, and the live run logs.

---

## 1. Problem

Knowledge-graph RAG systems such as **Graphiti** (by Zep) store facts with time stamps. When a new claim conflicts
with an old one, Graphiti applies one rule: **the newest claim always wins**. That rule fails in common situations:

| Situation | What newest-wins does | What should happen |
|---|---|---|
| A forum post says "X is the new CEO" | Replaces the real CEO | Weigh the evidence; an unreliable source should not win |
| A company appoints a 4th board member | Closes the other 3 memberships | All 4 are valid; a board has many members |
| 2024 revenue is reported after 2023 revenue | Treats them as competing values | Different years never conflict |
| A company restates last year's figure | Records it as a later "update" | It is a **correction**: the old value was never true |
| "Where did the 2025 CEO work *before joining*?" | Reads both hops at the same date | The second hop must be read on the day before the CEO started |

## 2. Goal

Build **ChronoGraph**, which sits on top of graphiti-core and Neo4j. Graphiti still extracts facts from text with an
LLM, but ChronoGraph replaces the conflict rule with five features. Every decision is traceable and visible live in
a web UI, next to two baselines.

## 3. The five features

| | Feature | Idea in one line |
|---|---|---|
| **F1** | Cardinality gate | Each relation is *functional* (CEO), *multi-valued* (board), *time-series* (revenue per year) or *immutable* (founding date). Only facts that can really conflict compete. |
| **F2** | Evidence-weighted belief and learned trust | A dispute is settled by support from reliable sources: belief = support / total support, accepted at ≥ 0.7 and rejected at ≤ 0.3. Source reliability r = (k·prior + agree) / (k + agree + disagree) is learned from how past disputes ended. |
| **F3** | Change-type semantics | Each conflict is classified as an **update** (the world changed), **correction** (the old value was wrong), **refinement** ("Pune" → "Tech Park, Pune") or **dispute**. Each type changes the timeline differently. |
| **F4** | Per-hop temporal assembly | In a multi-hop question, each hop is evaluated at its own time (*query*, *before_start*, *at_start*, …). |
| **F5** | Revision-triggered summary refresh | Only the summaries that cover revised facts are regenerated. |

Rules are tried first and are deterministic: text cues such as "restated" or "appointed", self-correction, same-date
checks, and the suffix check for refinements. The LLM is consulted only when no rule applies.

## 4. Architecture

```
React UI (Live Trace · Timeline · Compare · Results · Sources)
        │  REST + Server-Sent Events (live trace)
FastAPI backend ── Workspace: ChronoGraph engine + 2 baselines on the same claims
        │
Pure-Python rule engine (F1–F5)  ──  Store interface ──  in-memory (offline) | Neo4j (live)
                                 ──  LLM interface   ──  deterministic rules (offline) | Gemini/OpenAI/… (live)
        │
graphiti-core: LLM extraction + entity resolution (live mode)
```

- **The engine is pure Python.** It has no database, web or LLM imports, and a test enforces this. Every rule is
  therefore deterministic and unit-testable.
- **Offline mode** runs the whole demo without an API key, Docker or a database.
- **Live mode** uses Neo4j 5.26 (Docker), graphiti-core 0.32.1 and a real LLM. Gemini, OpenAI, Anthropic and Ollama
  are all supported through environment settings.
- **Every decision emits a trace event**, and the UI shows each one live.

Detailed diagrams are in `docs/ARCHITECTURE.md`: component, data model and revision sequence, all in Mermaid.

## 5. Technology stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, Pydantic v2, uvicorn, pytest, ruff, uv |
| Graph | Neo4j 5.26 (Docker Compose), graphiti-core 0.32.1, neo4j Python driver |
| LLM | Gemini `gemini-3.5-flash-lite` + `gemini-embedding-001` (used); OpenAI, Anthropic and Ollama supported |
| Frontend | React 18, Vite, TypeScript, Tailwind CSS, React Flow, Recharts, Server-Sent Events |
| Tooling | pre-commit (ruff + tests), GitHub Actions CI, a one-command launcher `start.ps1` |

## 6. How it was built: 8 phases

| Phase | Delivered |
|---|---|
| 1 | Skeleton, tooling, Docker Compose, configuration |
| 2 | Pure engine port (F1–F5 plus both baselines). It reproduces the reference prototype **exactly** on 6 seeds |
| 3 | Evaluation harness: 9 experiments, metrics, statistical tests |
| 4 | REST API with a live, resumable trace stream (SSE) |
| 5 | UI: Live Trace and Sources pages |
| 6 | UI: Timeline, Compare (feature toggles) and Results dashboard |
| 7 | Live mode: Neo4j store, Graphiti adapter, real-LLM port with fallbacks |
| 8 | Documentation, CI, pre-commit, fresh-clone check, launcher |

Size: about 8,100 lines of Python and TypeScript, 126 automated tests, and 12 commits.

## 7. Evaluation setup

- **Synthetic world:** 60 companies over 2016–2026, from a generator ported exactly from the reference prototype.
  - 12 sources with different reliability: official (prior 0.9, accuracy 0.99), news (0.7, 0.93) and forum (0.4, 0.45).
  - The world includes CEO changes, previous employers, boards growing from 3 to 6 members, and revenue for
    2019–2025, where 20% of figures are wrong and later restated.
  - Headquarters are refined for 40% of companies. Forum attacks with false CEO claims are injected, and 10% of
    documents arrive late.
- **About 908 questions per world**, in 6 types: current CEO, CEO as of a date, multi-hop "before joining", board
  (exact set), headquarters, and revenue per year.
- **Systems compared:**
  - **Newest-wins:** Graphiti's rule.
  - **Latest-document:** vector-RAG style; answers from the most recent document.
  - **ChronoGraph.**
  - Two trust variants: **UniformTrust** (every source fixed at 0.6) and **LearnedFromUniform** (all priors 0.5, then
    learned).
- **Five random seeds (1–5)**, reported as mean ± standard deviation. Seed 7 is used for single-run statistics.

## 8. Main result: accuracy

**Overall accuracy, mean ± sd over 5 seeds:**

| System | Overall | Current CEO | CEO as-of | Multi-hop | Board | HQ | Revenue |
|---|---|---|---|---|---|---|---|
| **ChronoGraph** | **0.948 ± 0.006** | **0.963** | **0.978** | **0.944** | **0.717** | **0.960** | **0.968** |
| Newest-wins (Graphiti) | 0.710 ± 0.004 | 0.680 | 0.926 | 0.000 | 0.000 | 0.943 | 0.962 |
| Latest-document RAG | 0.715 ± 0.002 | 0.697 | 0.945 | 0.000 | 0.000 | 0.947 | 0.963 |
| UniformTrust (no learned trust) | 0.924 ± 0.009 | 0.747 | 0.970 | 0.918 | 0.717 | 0.943 | 0.962 |
| LearnedFromUniform | 0.911 ± 0.017 | 0.890 | 0.900 | 0.863 | 0.717 | 0.943 | 0.958 |

**Key message:** ChronoGraph is **+23.8 points** above newest-wins. Both baselines score **0** on multi-hop and board
questions.

**Statistical significance (seed 7, exact McNemar test, 908 questions):**
- ChronoGraph vs newest-wins: 221 questions only ChronoGraph got right, 0 only newest-wins got right, **p = 5.9 × 10⁻⁶⁷**.
- ChronoGraph vs latest-document: 219 vs 0, p = 2.4 × 10⁻⁶⁶.
- ChronoGraph vs UniformTrust: 26 vs 0, p = 3.0 × 10⁻⁸.

Seed 7 correct answers: ChronoGraph 865/908, newest-wins 644/908, latest-document 646/908.

## 9. Cost: LLM calls for conflict handling

Mean over 5 seeds:

| System | LLM calls |
|---|---|
| ChronoGraph | **93** |
| Newest-wins | 1,434 |

ChronoGraph needs **about 15× fewer LLM calls**. The rules settle most conflicts, and the LLM is asked only when no
rule applies. On seed 7 the counts are 77 vs 1,449.

## 10. Ablation: every feature matters

Overall accuracy with one feature switched off, mean over 5 seeds:

| Variant | Overall | Biggest drop |
|---|---|---|
| Full ChronoGraph | **0.948** | |
| without F1 (cardinality) | 0.501 | board 0.717 → 0.000, revenue 0.968 → 0.140; LLM calls rise to 540 |
| without F2 (belief/trust) | 0.884 | current CEO 0.963 → 0.697 |
| without F3 (change types) | 0.636 | current CEO 0.963 → 0.237, CEO as-of → 0.253, HQ → 0.567 |
| without F4 (per-hop time) | 0.789 | multi-hop 0.944 → 0.000 |

All seven of these numbers match the reference prototype exactly (0.948, 0.710, 0.715, 0.501, 0.884, 0.636, 0.789),
which the regression tests check.

## 11. Robustness to false-source attacks

Current-CEO accuracy as the share of companies attacked by false forum claims grows (mean of seeds 1–3):

| False-claim rate | 0.0 | 0.1 | 0.2 | 0.3 | 0.4 | 0.5 |
|---|---|---|---|---|---|---|
| **ChronoGraph** | **0.961** | **0.928** | **0.956** | **0.939** | **0.961** | **0.956** |
| Newest-wins | 0.950 | 0.789 | 0.600 | 0.478 | 0.211 | 0.000 |
| Latest-document | 0.961 | 0.800 | 0.622 | 0.494 | 0.256 | 0.044 |

**Key message:** ChronoGraph stays about flat at 0.93–0.96, while newest-wins falls to 0. On the attacked companies
in the main run, ChronoGraph kept the true CEO 92.1% of the time; newest-wins kept it 0% of the time and
latest-document 2.2%.

## 12. Robustness to noisy and late sources

Overall accuracy as news accuracy falls (mean of 3 seeds):

| News accuracy | 0.99 | 0.93 | 0.85 | 0.75 | 0.65 |
|---|---|---|---|---|---|
| **ChronoGraph** | **0.987** | **0.947** | **0.890** | **0.822** | **0.774** |
| Newest-wins | 0.737 | 0.712 | 0.678 | 0.631 | 0.593 |

**Late-arriving documents:** ChronoGraph stays at 0.947–0.953 for late rates of 0–50%, and newest-wins stays at
0.710–0.722. ChronoGraph places late facts correctly on the timeline.

## 13. Learned source trust

Source trust after one world (seed 7). Each source starts at its prior and learns from settled disputes:

| Source type | Prior | True accuracy | Learned reliability |
|---|---|---|---|
| official (3 sources) | 0.90 | 0.99 | 0.93 – 0.94 (all agreed) |
| news (5 sources) | 0.70 | 0.93 | 0.81 – 0.85 (all agreed) |
| forum (4 sources) | 0.40 | 0.45 | 0.21 – 0.25 (lost 6–9 disputes each) |

**Key message:** trust moves toward true reliability. The system learns *not to trust the forums*, and nobody
labelled them as bad.

## 14. Change-type classification (F3)

Seed 7 produced 540 change events: 368 updates, 83 corrections, 61 disputes and 28 refinements. Against the
generator's ground truth:

- Every restatement (83 of 83) was classified as a **correction**.
- Every false forum claim (23 of 23) became a **dispute**, which F2 then settled.
- Late documents were mostly handled as updates (25 of 26).

Calibration of belief scores, pooled over seeds (311 contested facts): **ECE = 0.175, Brier = 0.116**.

## 15. Sensitivity: no fine-tuning needed

Overall accuracy stays between 0.942 and 0.948 across all parameter settings tried:

| Parameter | Values tried | Overall accuracy |
|---|---|---|
| Thresholds θ_high / θ_low | 0.6/0.3, 0.7/0.3, 0.9/0.3, 0.7/0.4 | 0.946 – 0.948 |
| Prior strength k | 2, 10, 20, 50 | 0.942 – 0.948 |
| Missing text cues | 0%, 30%, 60% dropped | 0.948, 0.947, 0.943 |

## 16. Efficiency: F5 and scaling

**F5 summary refresh:** 119 summaries regenerated instead of 720 when everything is rebuilt, **6× fewer**. Refresh
time was 2.9 ms vs 15.4 ms.

**Scaling (seed 7 setting, up to 2,000 companies):**

| Companies | Claims | Questions | ChronoGraph acc. | Newest-wins acc. | ChronoGraph LLM calls | Newest-wins LLM calls |
|---|---|---|---|---|---|---|
| 60 | 2,263 | 908 | 0.953 | 0.709 | 77 | 1,449 |
| 200 | 7,655 | 3,054 | 0.941 | 0.701 | 300 | 4,928 |
| 500 | 18,972 | 7,560 | 0.938 | 0.706 | 735 | 12,192 |
| 1,000 | 37,987 | 15,188 | 0.937 | 0.706 | 1,433 | 24,393 |
| 2,000 | 75,956 | 30,370 | 0.940 | 0.707 | 2,756 | 48,771 |

- **Accuracy holds** at about 0.94 at 33× the data.
- **LLM calls stay about 18× lower** than newest-wins.
- **Engine cost** is about 40 µs per claim, and peak memory is 43 MB for 76k claims.

## 17. Error analysis (seed 7, 43 of 908 wrong)

| Question type | Wrong | Typical cause |
|---|---|---|
| Board (exact set) | 15 | One false member slipped in alongside the 5–6 real ones |
| Revenue | 13 | A wrong figure that was never restated, from a single source |
| CEO as-of | 5 | A false claim with enough early support |
| Multi-hop | 2 wrong + 5 no answer | Previous employer not reported, or the first hop was wrong |
| HQ | 2 | |
| Current CEO | 1 | |

## 18. Live run: real text, a real LLM, real Neo4j

Four short news paragraphs about a fictional company, **Nimbus Robotics**, were processed end to end by Graphiti
extraction with Gemini, then ChronoGraph, with Neo4j for storage. The command was `.\start.ps1 -LiveDemo`, which
took 159 s in total. The paragraphs were:
1. A press release: Meera Iyer appointed CEO (Feb 2024), previously at Orion Systems, headquartered in Bengaluru.
2. A news article: FY2024 revenue of 40 Cr; Anil Kapoor and Sara Thomas on the board.
3. A press release: "Correction: … restated its FY2024 revenue to 36 Cr".
4. A forum rumour: "Daniel Roy is reportedly the new CEO".

| Question | ChronoGraph | Newest-wins (Graphiti rule) |
|---|---|---|
| Who is the CEO now? | **Meera Iyer ✓**: the rumour lost the dispute (belief 0.79); forum trust 0.40 → 0.36 | Daniel Roy ✗ |
| 2024 revenue? | **36 Cr ✓**: F3 correction | 40 Cr ✗ |
| Where did the 2024 CEO work before joining? | **Orion Systems ✓**: F4 per-hop time | Nimbus Robotics ✗ |
| Who sits on the board? | **Anil Kapoor, Sara Thomas ✓**: F1 multi-valued | Sara Thomas ✗ |
| **Score** | **4/4** | **0/4** |

Cost: 14 Graphiti extraction calls and 2 ChronoGraph calls for the 4 paragraphs.

In the UI on the same live stack:
- A typed paragraph ("+ Add episode") was extracted and ingested in about 23 s.
- The Acme demo loaded onto Neo4j answered 4/4 correctly.

## 19. The user interface

Screenshots are in `docs/screenshots/`:

| View | Shows | Screenshot |
|---|---|---|
| Live Trace | Every decision streaming live (F1 → F3 → F2 → F5), the Cypher run, trust changes, and answers next to both baselines | `live_trace.png`, `live_mode_batch.png` |
| Attack | The "Inject false source" button: the forum claim is rejected and the forum's trust drops | `attack.png` |
| Timeline | Fact bars by validity period, an as-of slider, and the F4 hop arrows | `timeline_hops.png` |
| Compare | Questions × systems, with switches to turn F1–F4 off live | `compare.png` |
| Results | Charts of all experiments from the results files | `results.png` |
| Sources | Learned trust per source, editable priors, the relation registry, summaries | `sources.png` |
| Live episode | Free text going through Graphiti and the LLM, then ChronoGraph | `live_mode_episode.png` |

## 20. Engineering quality

- **Correctness:**
  - The ported engine matches the reference prototype exactly; the regression tests cover seeds 1–5 and 7.
  - **126 automated tests** cover each feature, the API, the live adapter and the Neo4j store (including "the demo
    on Neo4j gives the same result as in memory").
- **No invented numbers:** every UI and report number comes from executed code, and the results files record seed,
  timestamp and git commit.
- **Graceful degradation:**
  - If Neo4j or the API key is missing, the app still starts and explains what is missing.
  - If the LLM fails or rate-limits, the call is retried; if it still fails, a deterministic rule decides and the
    trace marks it as a `fallback`.
- **Safety checks on the LLM:**
  - A low-trust source can never cause an "update".
  - A faithfulness check rejects answer text that does not match the engine's values.
- **Tooling:** CI (GitHub Actions), pre-commit hooks, and a one-command launcher.

## 21. Challenges and how they were solved

| Challenge | Solution |
|---|---|
| Reproducing the prototype exactly (random-number order, date arithmetic) | Integer yyyymmdd time keys; the generator's draw order was fixed; regression tests |
| Graphiti is async, the engine is sync | Private event-loop threads; slow LLM work runs off the web server's loop |
| The LLM ignored the requested edge direction (person→company) | Direction is read from the fact sentence ("CEO of X", "X's board") |
| Graphiti does not extract money amounts | A revenue text pattern fills the gap |
| Gemini free tier: 429 quota and 503 "high demand" errors | Retry with backoff around the whole extraction and every LLM call |
| The small LLM sometimes dropped rumours, or wrote "no valid fact" while the answer existed | Explicit extraction instructions, plus the writer faithfulness guard |
| Windows Application Control blocked tool launchers | `python -m` invocation and a plain venv; documented |

## 22. Limitations

- **Board answers (0.717)** must match the exact set, so one false member makes the whole answer wrong.
- **Offline question understanding** is template-based. Live mode uses the LLM planner.
- **The free-tier Gemini key** makes live batches slow: a few minutes for 5 questions.
- **Small-model extraction is nondeterministic**: incidental dates vary between runs. The answers are decided by
  ChronoGraph's rules.
- **Evaluation uses a synthetic world.** It is controlled and reproducible, but not real news.

## 23. Future work

- Evaluate on real news corpora with human-labelled timelines.
- Partial credit and per-member belief for multi-valued answers.
- Learn the F3 change-type rules from data, and calibrate belief thresholds per relation.
- Plug ChronoGraph into Graphiti as a native conflict-resolution hook.

## 24. Conclusion

ChronoGraph replaces Graphiti's "newest claim wins" rule with five explainable features.

- **Accuracy:** 0.948 against 0.710 for newest-wins (p ≈ 10⁻⁶⁷).
- **Robustness:** stays robust when up to half the companies are attacked, where newest-wins drops to 0.
- **Cost:** about 15× fewer LLM calls.
- **Real-world check:** works end to end on Neo4j with a real LLM, answering 4/4 live questions where newest-wins
  answered 0/4.

---

## Appendix A: suggested slide outline (about 15 slides)

1. **Title:** ChronoGraph, temporal GraphRAG.
2. **Problem:** the table in §1, with the CEO-rumour example.
3. **Goal and approach:** §2, with the architecture diagram from §4.
4. **The five features:** §3, one icon per feature.
5. **Tech stack and build phases:** §5 and §6.
6. **Evaluation setup:** §7.
7. **Main result:** a bar chart of overall accuracy from §8, with the McNemar p-value.
8. **Ablation:** a bar chart from §10 ("every feature matters").
9. **Attack robustness:** a line chart from §11 (ChronoGraph flat, newest-wins falling to 0).
10. **Noise and learned trust:** §12 and §13.
11. **Efficiency:** LLM calls (§9), F5 and scaling (§16).
12. **Live run:** the §18 table plus a screenshot.
13. **UI demo:** screenshots from §19, or a live demo.
14. **Challenges, limitations and future work:** §21–23.
15. **Conclusion:** §24.

## Appendix B: how to run (for the demo)

```powershell
cd "D:\VS Code\Python\EDI Sem_7 Temporal Graph"
.\start.ps1 -Offline     # offline demo: no Docker or key
.\start.ps1 -LiveDemo    # live: Neo4j + Gemini (Docker Desktop must be running)
```
The app opens at http://localhost:5173. Click **Load demo**, then **Run batch**, then **Inject false source**.

Reproduce all results: `cd backend; uv run python -m app.eval.run_all --seeds 1 2 3 4 5` (about 15 s).
