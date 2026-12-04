import type {
  AnswerRecord, AnswersOut, CompareOut, EntityOut, EvalJob, EvalResults, Flags, Health, OpResult,
  RegistryEntry, SourceOut, SummariesOut, TimelineOut, TraceEvent, WorkspaceInfo, Cardinality,
} from "./types";

// Same-origin by default (Vite proxies /api to :8000); override with VITE_API_BASE.
export const API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api";

export class ApiError extends Error {
  constructor(public status: number, public detail: unknown) {
    super(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
}

async function req<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {};
  const res = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: { ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...(rest.headers ?? {}) },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? data ?? res.statusText);
  return data as T;
}

export const api = {
  health: () => req<Health>("/health"),
  workspace: () => req<WorkspaceInfo>("/workspace"),
  reset: () => req<OpResult>("/workspace/reset", { method: "POST", json: {} }),
  loadDemo: () => req<OpResult>("/workspace/load-demo", { method: "POST" }),
  loadSynthetic: (seed: number) => req<OpResult>("/workspace/load-synthetic", { method: "POST", json: { seed } }),
  entities: () => req<EntityOut[]>("/entities"),

  sources: () => req<SourceOut[]>("/sources"),
  addSource: (s: { id: string; type: string; prior?: number; name?: string }) =>
    req<SourceOut>("/sources", { method: "POST", json: s }),
  patchSource: (id: string, prior: number) => req<SourceOut>(`/sources/${encodeURIComponent(id)}`, { method: "PATCH", json: { prior } }),
  episodeText: (source_id: string, text: string, reference_time: string) =>
    req<OpResult>("/episodes", { method: "POST", json: { source_id, text, reference_time } }),
  episodeClaim: (source_id: string, c: { s: string; p: string; o: string; valid_from: string; cue: string; period?: number | null }) =>
    req<OpResult>("/episodes", { method: "POST", json: { source_id, claims: [c] } }),
  attack: (a: { source_id: string; subject: string; relation: string; object: string; valid_from: string }) =>
    req<OpResult>("/attack", { method: "POST", json: a }),

  runBatch: (questions: string[], flags?: Flags, t_q?: string) =>
    req<{ batch_id: string; questions: number }>("/questions/batch", { method: "POST", json: { questions, flags, t_q } }),
  answers: (batchId: string) => req<AnswersOut>(`/answers/${batchId}`),
  trace: (batchId: string) => req<{ events: TraceEvent[]; done: boolean; kind: string; meta: Record<string, any> }>(`/trace/${batchId}`),
  compare: (questions: string[], flags: Flags, t_q?: string) => req<CompareOut>("/compare", { method: "POST", json: { questions, flags, t_q } }),
  explain: (question: string, t_q?: string) => req<AnswerRecord>("/explain", { method: "POST", json: { question, t_q } }),

  timeline: (entity: string, relation?: string) =>
    req<TimelineOut>(`/timeline/${encodeURIComponent(entity)}${relation ? `?relation=${encodeURIComponent(relation)}` : ""}`),
  registry: () => req<RegistryEntry[]>("/registry"),
  putRegistry: (relation: string, cardinality: Cardinality) =>
    req<RegistryEntry>(`/registry/${encodeURIComponent(relation)}`, { method: "PUT", json: { cardinality } }),
  summaries: (entity: string) => req<SummariesOut>(`/summaries/${encodeURIComponent(entity)}`),
  refreshSummaries: () => req<{ refreshed: number }>("/summaries/refresh", { method: "POST" }),

  evalRun: (experiments?: string[], seeds?: number[]) => req<EvalJob>("/eval/run", { method: "POST", json: { experiments, seeds } }),
  evalJob: (id: string) => req<EvalJob>(`/eval/jobs/${id}`),
  evalResults: () => req<EvalResults>("/eval/results"),
};

export const streamUrl = (batchId: string) => `${API_BASE}/trace/${batchId}/stream`;
