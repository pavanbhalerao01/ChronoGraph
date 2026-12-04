// Mirrors backend Pydantic models / JSON responses (backend/app/models/api.py, app/api/*).
export type EdgeState = "SUPPORTED" | "CONTESTED" | "SUPERSEDED" | "RETRACTED" | "REFINED" | "REJECTED";
export type Stage = "INGEST" | "F1" | "F3" | "F2" | "CORROBORATE" | "F5" | "PLAN" | "F4" | "ANSWER" | "BASELINE";
export type Cardinality = "functional" | "multi" | "series" | "immutable";

export interface Flags { f1: boolean; f2: boolean; f3: boolean; f4: boolean }

export interface WorkspaceInfo {
  mode: "offline" | "live";
  kind: "empty" | "demo" | "synthetic";
  n_sources: number;
  n_claims: number;
  n_edges: number;
  n_entities: number | null;
  llm_calls: { chronograph: number; newest_wins: number };
  t_now: string;
  suggested_questions: string[];
  episodes: number;
}

export interface Health {
  status: string;
  mode: string;
  neo4j: string;
  llm_provider: string;
  llm?: string;
  live_problem?: string | null;
  version: string;
  workspace: WorkspaceInfo;
}

export interface SourceOut {
  id: string;
  type: "official" | "news" | "forum" | "other";
  name: string | null;
  prior: number;
  agree: number;
  disagree: number;
  reliability: number;
  history: number[];
}

export interface EdgeBrief {
  id: string;
  o: string;
  state: EdgeState;
  belief: number;
  valid_from: string | null;
  invalid_at: string | null;
  sources: string[];
}

export interface TraceEvent {
  id: string;
  batch_id: string | null;
  question_id: string | null;
  seq: number;
  ts: string;
  stage: Stage;
  title: string;
  detail: Record<string, any>;
  edge_ids: string[];
  claim: Record<string, any> | null;
  states_before: Record<string, EdgeState>;
  states_after: Record<string, EdgeState>;
  beliefs: Record<string, number>;
  trust_changes: Record<string, [number, number]>;
  decided_by: string | null;
  llm_call: boolean;
  cypher: string | null;
}

export interface OpResult {
  ok: boolean;
  batch_id: string | null;
  counts: Record<string, any>;
  detail: Record<string, any>;
}

export interface PlanOut {
  qtype: string;
  anchor_entity: string;
  t_q: string;
  hops: { relation: string; direction: string; time_fn: string; period: number | null }[];
}

export interface HopOut {
  index: number;
  entity: string;
  relation: string;
  t: string;
  time_fn: string;
  cardinality: string;
  chosen: EdgeBrief[];
  candidates: EdgeBrief[];
  contested: EdgeBrief[];
}

export interface BaselineOut { label: string; values: string[]; correct: boolean | null; no_information: boolean }

export interface AnswerRecord {
  id: string;
  question: string;
  t_q: string;
  flags: Flags;
  error?: string;
  plan?: PlanOut;
  truth?: string[] | null;
  chronograph?: {
    values: string[];
    no_information: boolean;
    branches: string[][];
    hops: HopOut[];
    text: string;
    correct: boolean | null;
  };
  baselines?: Record<"NewestWins" | "LatestDocument", BaselineOut>;
  llm_calls?: { chronograph_ingest: number; chronograph_question: number; newest_wins_ingest: number };
}

export interface AnswersOut { batch_id: string; done: boolean; answers: AnswerRecord[] }

export interface TimelineEdge {
  id: string;
  s: string;
  p: string;
  o: string;
  period: number | null;
  valid_from: string;
  invalid_at: string | null;
  state: EdgeState;
  belief: number;
  change_type: string | null;
  corrected_by: string | null;
  refined_by: string | null;
  created: number;
  sources: { id: string; confidence: number; reliability: number }[];
}

export interface TimelineOut {
  entity: string;
  relation: string | null;
  t_now: string;
  relations: string[];
  edges: TimelineEdge[];
  newest_wins_edges: { id: string; p: string; o: string; period: number | null; valid_from: string; invalid_at: string | null; state: string }[];
}

export interface RegistryEntry { relation: string; cardinality: Cardinality; origin: "seed" | "llm" | "manual"; note?: string }

export interface SummaryVersion {
  id: string;
  scope: string;
  year: number | null;
  text: string;
  valid_from: number;
  invalid_at: number | null;
  dirty: boolean;
  covers: string[];
}

export interface SummariesOut {
  entity: string;
  versions: SummaryVersion[];
  pending_dirty_scopes: string[];
  counters: { rounds: number; dirty_refreshes: number; full_rebuild_equivalent: number };
}

export interface EntityOut { entity: string; relations: string[] }

export interface EvalJob { id: string; status: "running" | "done" | "error"; experiments: string[]; seeds: number[]; log: string[]; error: string | null }

export interface EvalMeta { experiment: string; timestamp: string; git_commit: string | null; seeds: number[]; seconds: number }

export interface EvalResults {
  available: boolean;
  index: Record<string, EvalMeta>;
  experiments: Record<string, { meta: EvalMeta; data: any }>;
}

export interface CompareOut { flags: Flags; rows: AnswerRecord[] }
