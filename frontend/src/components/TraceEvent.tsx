import type { EdgeState, TraceEvent as Evt } from "../api/types";
import BeliefBar from "./BeliefBar";
import CypherBlock from "./CypherBlock";
import StateChip from "./StateChip";

const STAGE_STYLE: Record<string, string> = {
  INGEST: "bg-slate-200 text-slate-700",
  F1: "bg-indigo-100 text-indigo-800",
  CORROBORATE: "bg-teal-100 text-teal-800",
  F3: "bg-purple-100 text-purple-800",
  F2: "bg-amber-100 text-amber-800",
  F5: "bg-cyan-100 text-cyan-800",
  PLAN: "bg-blue-100 text-blue-800",
  F4: "bg-sky-100 text-sky-800",
  ANSWER: "bg-green-100 text-green-800",
  BASELINE: "bg-slate-100 text-slate-600",
};

export function StageChip({ stage }: { stage: string }) {
  return <span className={`inline-block self-start min-w-[86px] rounded-md px-2 py-1 text-center text-[11px] font-bold ${STAGE_STYLE[stage] ?? "bg-slate-100"}`}>{stage}</span>;
}

export function Correct({ ok }: { ok: boolean | null | undefined }) {
  if (ok === null || ok === undefined) return null;
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${ok ? "bg-green-100 text-green-800" : "bg-red-100 text-red-700"}`}>{ok ? "correct" : "wrong"}</span>;
}

function TrustChanges({ changes }: { changes: Record<string, [number, number]> }) {
  const ks = Object.keys(changes);
  if (!ks.length) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-2 text-[11px]">
      {ks.map((k) => {
        const [a, b] = changes[k];
        return (
          <span key={k} className={`rounded px-1.5 py-0.5 ${b < a ? "bg-red-50 text-red-700" : "bg-green-50 text-green-700"}`}>
            trust {k}: {a.toFixed(3)} → <b>{b.toFixed(3)}</b>
          </span>
        );
      })}
    </div>
  );
}

function StateDiff({ before, after }: { before: Record<string, EdgeState>; after: Record<string, EdgeState> }) {
  const ids = Object.keys(after).filter((k) => before[k] !== after[k]);
  if (!ids.length) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-2 text-[11px]">
      {ids.map((id) => (
        <span key={id} className="inline-flex items-center gap-1">
          <span className="font-mono text-slate-500">{id}</span>
          {before[id] ? <StateChip state={before[id]} /> : <span className="text-slate-400">new</span>} → <StateChip state={after[id]} />
        </span>
      ))}
    </div>
  );
}

type EdgeLite = { id: string; o: string; state: EdgeState; belief: number; valid_from?: string | null; sources?: string[] };

function Body({ e }: { e: Evt }) {
  const d = e.detail ?? {};
  switch (e.stage) {
    case "INGEST":
      return e.claim ? (
        <div className="text-xs text-slate-600">
          cue <b>{e.claim.cue}</b> · valid from {e.claim.valid_from}
          {e.claim.period != null && <> · period {e.claim.period}</>} · published {e.claim.doc_date}
        </div>
      ) : null;
    case "F1":
      return (
        <div className="text-xs text-slate-600">
          {d.origin === "llm" ? "unknown relation → classified once by the LLM port and cached" : `cardinality ${d.cardinality}`}
          {d.f1 === false && <span className="ml-1 text-red-600">(F1 disabled: everything functional)</span>}
        </div>
      );
    case "CORROBORATE":
      return <div className="text-xs text-slate-600">sources now: {(d.edge?.sources ?? []).join(", ")}</div>;
    case "F3":
      return (
        <div className="text-xs text-slate-600">
          <span className="rounded bg-purple-50 px-1.5 py-0.5 font-bold uppercase text-purple-800">{d.type}</span>{" "}
          {d.rationale}
          <StateDiff before={e.states_before} after={e.states_after} />
          <TrustChanges changes={e.trust_changes} />
        </div>
      );
    case "F2": {
      const edges: EdgeLite[] = d.edges ?? [];
      return (
        <div className="text-xs text-slate-600">
          {Object.entries((d.support ?? {}) as Record<string, string>).map(([id, f]) => (
            <div key={id} className="font-mono text-[11px]">support({edges.find((x) => x.id === id)?.o ?? id}) = {f}</div>
          ))}
          <div className="mt-1 max-w-md">
            {edges.map((x) => (
              <BeliefBar key={x.id} label={x.o} value={e.beliefs[x.id] ?? x.belief} state={e.states_after[x.id] ?? x.state} sub={e.states_after[x.id] ?? x.state} />
            ))}
          </div>
          <div className="text-[11px] text-slate-500">θ_h = {d.theta_hi}, θ_ℓ = {d.theta_lo} · {d.settled ? "settled → source trust updated" : d.mode === "newest_wins" ? "F2 disabled: newest wins" : "not settled → no trust update"}</div>
          <TrustChanges changes={e.trust_changes} />
        </div>
      );
    }
    case "F5":
      return <div className="text-xs text-slate-600">dirty: {(d.scopes ?? []).join(", ")}</div>;
    case "PLAN":
      return d.hops ? (
        <div className="text-xs text-slate-600">
          {(d.hops as any[]).map((h, i) => (
            <span key={i} className="mr-2">hop {i + 1}: <b>{h.relation}</b>{h.period ? ` [${h.period}]` : ""} @ {h.time_fn}</span>
          ))}
        </div>
      ) : <div className="text-xs text-red-600">{d.error}</div>;
    case "F4": {
      const cands: EdgeLite[] = d.candidates ?? [];
      return (
        <div className="text-xs text-slate-600">
          time function <b>{d.time_fn}</b> → t = {d.t}
          {d.f4 === false && <span className="ml-1 text-red-600">(F4 disabled: global query time)</span>}
          <div className="mt-1 max-w-md">
            {cands.length === 0 && <div className="text-slate-400">no valid facts at t</div>}
            {cands.map((x) => (
              <BeliefBar key={x.id} label={`${x.o}${(d.chosen ?? []).includes(x.id) ? "  ✓" : ""}`} value={x.belief} state={x.state} sub={x.state} />
            ))}
          </div>
        </div>
      );
    }
    case "ANSWER":
      return (
        <div className="text-xs">
          <Correct ok={d.correct} /> {d.truth && d.correct === false && <span className="text-slate-500">expected {d.truth.join(", ")}</span>}
        </div>
      );
    case "BASELINE":
      return <div className="text-xs"><Correct ok={d.correct} /> <span className="text-slate-500">one global time {d.global_time}</span></div>;
    default:
      return null;
  }
}

export default function TraceEventCard({ e }: { e: Evt }) {
  return (
    <div className="flex gap-3 border-b border-slate-100 py-2.5 animate-[fadein_.35s_ease-out]">
      <StageChip stage={e.stage} />
      <div className="min-w-0 flex-1">
        <div className={`text-sm ${e.stage === "ANSWER" ? "font-semibold text-slate-900" : "text-slate-800"}`}>{e.title}</div>
        <Body e={e} />
        {e.cypher && <CypherBlock cypher={e.cypher} />}
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1 text-[11px] text-slate-500">
        {e.llm_call ? <span className="rounded bg-orange-100 px-1.5 py-0.5 font-semibold text-orange-800">1 LLM call</span> : <span>{e.decided_by ?? ""}</span>}
        <span className="font-mono">#{e.seq}</span>
      </div>
    </div>
  );
}
