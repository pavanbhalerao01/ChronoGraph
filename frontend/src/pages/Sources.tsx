import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { Cardinality, EntityOut, RegistryEntry, SummariesOut } from "../api/types";
import Sparkline from "../components/Sparkline";
import TrustBadge from "../components/TrustBadge";
import { useAppState } from "../hooks/useAppState";

const CARDS: Cardinality[] = ["functional", "multi", "series", "immutable"];

function PriorInput({ id, prior, onSaved }: { id: string; prior: number; onSaved: () => void }) {
  const [v, setV] = useState(prior.toFixed(2));
  useEffect(() => {
    setV(prior.toFixed(2));
  }, [prior]);
  const save = async () => {
    const n = Number(v);
    if (Number.isFinite(n) && n >= 0 && n <= 1 && Math.abs(n - prior) > 1e-9) {
      await api.patchSource(id, n);
      onSaved();
    }
  };
  return (
    <input className="input w-20 tabular-nums" value={v} aria-label={`prior for ${id}`} onChange={(e) => setV(e.target.value)}
      onBlur={save} onKeyDown={(e) => e.key === "Enter" && save()} />
  );
}

function Registry() {
  const [rows, setRows] = useState<RegistryEntry[]>([]);
  const [rel, setRel] = useState("");
  const [card, setCard] = useState<Cardinality>("functional");
  const [note, setNote] = useState<string | null>(null);
  const load = useCallback(() => api.registry().then(setRows), []);
  useEffect(() => {
    load();
  }, [load]);
  const put = async (relation: string, c: Cardinality) => {
    const r = await api.putRegistry(relation, c);
    setNote(`${r.relation}: ${r.cardinality} (${r.note ?? r.origin})`);
    await load();
  };
  return (
    <div className="card">
      <h3 className="card-title">F1 · cardinality registry</h3>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Relation</th><th>Cardinality</th><th>Origin</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.relation} className="border-t border-slate-100">
              <td className="py-1 font-mono text-xs">{r.relation}</td>
              <td>
                <select className="input" value={r.cardinality} aria-label={`cardinality of ${r.relation}`} onChange={(e) => put(r.relation, e.target.value as Cardinality)}>
                  {CARDS.map((c) => <option key={c}>{c}</option>)}
                </select>
              </td>
              <td><span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${r.origin === "manual" ? "bg-purple-100 text-purple-800" : r.origin === "llm" ? "bg-orange-100 text-orange-800" : "bg-slate-100 text-slate-600"}`}>{r.origin}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
      <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (rel.trim()) void put(rel.trim(), card).then(() => setRel("")); }}>
        <input className="input flex-1" placeholder="new relation, e.g. acquired by" value={rel} onChange={(e) => setRel(e.target.value)} aria-label="new relation" />
        <select className="input" value={card} onChange={(e) => setCard(e.target.value as Cardinality)} aria-label="new relation cardinality">
          {CARDS.map((c) => <option key={c}>{c}</option>)}
        </select>
        <button className="btn-primary" type="submit">Set</button>
      </form>
      {note && <p className="mt-2 text-xs text-slate-500">{note}</p>}
    </div>
  );
}

function Summaries() {
  const [entities, setEntities] = useState<EntityOut[]>([]);
  const [entity, setEntity] = useState("");
  const [data, setData] = useState<SummariesOut | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    void api.entities().then((es) => {
      setEntities(es);
      if (es.length && !es.find((x) => x.entity === entity)) setEntity(es.find((x) => x.entity === "Acme")?.entity ?? es[0].entity);
    });
  }, [entity]);
  const load = useCallback(() => { if (entity) void api.summaries(entity).then(setData).catch(() => setData(null)); }, [entity]);
  useEffect(() => {
    load();
  }, [load]);
  const current = data?.versions.filter((v) => v.invalid_at === null) ?? [];
  const old = data?.versions.filter((v) => v.invalid_at !== null) ?? [];
  return (
    <div className="card">
      <div className="mb-3 flex items-center gap-2">
        <h3 className="text-sm font-semibold text-navy">F5 · summaries</h3>
        <select className="input" value={entity} onChange={(e) => setEntity(e.target.value)} aria-label="entity">
          {entities.map((e) => <option key={e.entity}>{e.entity}</option>)}
        </select>
        <button className="btn-ghost" onClick={load}>Reload</button>
        <button className="btn-primary ml-auto" onClick={async () => { const r = await api.refreshSummaries(); setMsg(`${r.refreshed} dirty summary scope(s) regenerated`); load(); }}>Refresh dirty</button>
      </div>
      {!entities.length && <p className="text-sm text-slate-500">No entities yet.</p>}
      {data && (
        <>
          <div className="mb-2 text-xs text-slate-500">
            refresh rounds {data.counters.rounds} · regenerated {data.counters.dirty_refreshes} scope(s) vs {data.counters.full_rebuild_equivalent} for full rebuilds
            {data.pending_dirty_scopes.length > 0 && <> · <span className="font-semibold text-amber-700">dirty: {data.pending_dirty_scopes.join(", ")}</span></>}
          </div>
          {msg && <div className="mb-2 text-xs text-green-700">{msg}</div>}
          {current.length === 0 && <p className="text-sm text-slate-500">No summary yet for {entity}. Press “Refresh dirty”.</p>}
          <ul className="space-y-2">
            {current.map((v) => (
              <li key={v.id} className={`rounded-lg border p-2 text-sm ${v.dirty ? "border-amber-300 bg-amber-50" : "border-slate-200"}`}>
                <div className="mb-1 flex items-center gap-2 text-xs">
                  <span className="font-mono">{v.scope}</span>
                  <span className="text-slate-400">version {v.id} · since round {v.valid_from}</span>
                  {v.dirty && <span className="rounded-full bg-amber-200 px-2 font-semibold text-amber-900">dirty</span>}
                </div>
                {v.text}
              </li>
            ))}
          </ul>
          {old.length > 0 && (
            <details className="mt-2 text-xs text-slate-500">
              <summary className="cursor-pointer">{old.length} closed version(s)</summary>
              <ul className="mt-1 space-y-1">{old.map((v) => <li key={v.id}><span className="font-mono">{v.scope}</span> [{v.valid_from}–{v.invalid_at}) {v.text}</li>)}</ul>
            </details>
          )}
        </>
      )}
    </div>
  );
}

export default function Sources() {
  const { sources, refresh } = useAppState();
  useEffect(() => {
    refresh();
  }, [refresh]);
  return (
    <div className="grid gap-4" style={{ gridTemplateColumns: "minmax(0,1.3fr) minmax(0,1fr)" }}>
      <div className="space-y-4">
        <div className="card">
          <h3 className="card-title">F2 · sources and learned trust</h3>
          {sources.length === 0 && <p className="text-sm text-slate-500">No sources yet. Load the demo on the Live Trace tab.</p>}
          {sources.length > 0 && (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-slate-500"><th className="py-1">Source</th><th>Type</th><th>Prior</th><th>Agree</th><th>Disagree</th><th>Reliability</th><th>History</th></tr>
              </thead>
              <tbody>
                {sources.map((s) => (
                  <tr key={s.id} className="border-t border-slate-100">
                    <td className="py-1.5">{s.name ?? s.id}<div className="font-mono text-[11px] text-slate-400">{s.id}</div></td>
                    <td className="text-xs">{s.type}</td>
                    <td><PriorInput id={s.id} prior={s.prior} onSaved={refresh} /></td>
                    <td className="tabular-nums">{s.agree}</td>
                    <td className="tabular-nums">{s.disagree}</td>
                    <td><TrustBadge value={s.reliability} /></td>
                    <td><Sparkline values={s.history} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="mt-2 text-xs text-slate-500">r = (k·prior + agree) / (k + agree + disagree), k = prior strength. Agree/disagree count settled disputes and corrections (self-corrections exempt).</p>
        </div>
        <Summaries />
      </div>
      <Registry />
    </div>
  );
}
