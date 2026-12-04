import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AnswerRecord, Flags } from "../api/types";
import { Correct } from "../components/TraceEvent";
import { useAppState } from "../hooks/useAppState";

const FEATURES: { key: keyof Flags; name: string; what: string }[] = [
  { key: "f1", name: "F1 cardinality gate", what: "multi-valued and time-series facts never compete" },
  { key: "f2", name: "F2 evidence-weighted belief", what: "disputes settled by reliable support, trust learned" },
  { key: "f3", name: "F3 change types", what: "update / correction / refine / dispute" },
  { key: "f4", name: "F4 per-hop time", what: "each hop evaluated at its own time" },
];

function Cell({ values, ok, err }: { values?: string[]; ok?: boolean | null; err?: string }) {
  if (err) return <span className="text-xs text-red-600">{err}</span>;
  return <span>{values?.length ? values.join(", ") : <span className="text-slate-400">no answer</span>} <Correct ok={ok} /></span>;
}

export default function Compare() {
  const { health, refresh } = useAppState();
  const ws = health?.workspace;
  const [text, setText] = useState("");
  const [flags, setFlags] = useState<Flags>({ f1: true, f2: true, f3: true, f4: true });
  const [full, setFull] = useState<AnswerRecord[] | null>(null);
  const [abl, setAbl] = useState<AnswerRecord[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!text && ws?.suggested_questions.length) setText(ws.suggested_questions.join("\n"));
  }, [ws?.suggested_questions, text]);

  const ablated = !(flags.f1 && flags.f2 && flags.f3 && flags.f4);
  const run = async (f: Flags = flags) => {
    const qs = text.split("\n").map((q) => q.trim()).filter(Boolean);
    if (!qs.length) return;
    setBusy(true);
    setErr(null);
    try {
      const all = { f1: true, f2: true, f3: true, f4: true };
      const [a, b] = await Promise.all([api.compare(qs, all), f.f1 && f.f2 && f.f3 && f.f4 ? null : api.compare(qs, f)]);
      setFull(a.rows);
      setAbl(b ? b.rows : null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const toggle = (k: keyof Flags) => {
    const f = { ...flags, [k]: !flags[k] };
    setFlags(f);
    if (full) void run(f);
  };
  const count = (rows: AnswerRecord[] | null, pick: (r: AnswerRecord) => boolean | null | undefined) =>
    rows ? `${rows.filter((r) => pick(r) === true).length}/${rows.filter((r) => pick(r) !== null && pick(r) !== undefined).length}` : "";

  return (
    <div className="grid gap-4" style={{ gridTemplateColumns: "340px minmax(0,1fr)" }}>
      <div className="space-y-4">
        <div className="card">
          <h3 className="card-title">Questions (one per line)</h3>
          <textarea className="input h-48 w-full font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} aria-label="questions" />
          <div className="mt-2 flex flex-wrap gap-2">
            <button className="btn-primary" disabled={busy} onClick={() => run()}>{busy ? "Comparing…" : "Compare"}</button>
            {ws?.kind === "empty" && <button className="btn-ghost" onClick={async () => { await api.loadDemo(); await refresh(); setText(""); }}>Load demo</button>}
            <button className="btn-ghost" onClick={async () => { await api.loadSynthetic(7); await refresh(); setText(""); setFull(null); setAbl(null); }}>Use synthetic world (seed 7)</button>
          </div>
          <p className="mt-2 text-xs text-slate-500">Workspace: {ws?.kind ?? "…"} · {ws?.n_claims ?? 0} claims</p>
          {err && <p className="mt-2 text-xs text-red-600">{err}</p>}
        </div>
        <div className="card">
          <h3 className="card-title">Feature toggles</h3>
          <p className="mb-2 text-xs text-slate-500">Switching a feature off rebuilds ChronoGraph from the same claims with that feature disabled (backend ablation flags).</p>
          {FEATURES.map((f) => (
            <label key={f.key} className="flex cursor-pointer items-start gap-2 border-b border-slate-100 py-2 last:border-0">
              <input type="checkbox" className="mt-1" checked={flags[f.key]} onChange={() => toggle(f.key)} />
              <span>
                <span className="text-sm font-medium">{f.name}</span>
                <span className="block text-xs text-slate-500">{f.what}</span>
              </span>
            </label>
          ))}
        </div>
      </div>
      <div className="card overflow-x-auto">
        <h3 className="card-title">Questions × systems</h3>
        {!full && <p className="text-sm text-slate-500">Press Compare to answer every question with all systems.</p>}
        {full && (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-slate-500">
                <th className="py-1">Question</th>
                <th>Expected</th>
                <th>ChronoGraph (all features) {count(full, (r) => r.chronograph?.correct)}</th>
                {ablated && <th className="text-red-700">ChronoGraph without {FEATURES.filter((f) => !flags[f.key]).map((f) => f.key.toUpperCase()).join(", ")} {count(abl, (r) => r.chronograph?.correct)}</th>}
                <th>Newest-wins {count(full, (r) => r.baselines?.NewestWins.correct)}</th>
                <th>Latest-doc {count(full, (r) => r.baselines?.LatestDocument.correct)}</th>
              </tr>
            </thead>
            <tbody>
              {full.map((r, i) => {
                const a = abl?.[i];
                const changed = a && a.chronograph?.correct !== r.chronograph?.correct;
                return (
                  <tr key={r.id} className={`border-t border-slate-100 align-top ${changed ? "bg-red-50" : ""}`}>
                    <td className="py-1.5 pr-2">{r.question}</td>
                    <td className="pr-2 text-xs text-slate-600">{r.truth?.join(", ") ?? "unknown"}</td>
                    <td className="pr-2"><Cell values={r.chronograph?.values} ok={r.chronograph?.correct} err={r.error} /></td>
                    {ablated && <td className="pr-2"><Cell values={a?.chronograph?.values} ok={a?.chronograph?.correct} err={a?.error} /></td>}
                    <td className="pr-2"><Cell values={r.baselines?.NewestWins.values} ok={r.baselines?.NewestWins.correct} err={r.error} /></td>
                    <td><Cell values={r.baselines?.LatestDocument.values} ok={r.baselines?.LatestDocument.correct} err={r.error} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {ablated && full && <p className="mt-2 text-xs text-slate-500">Rows highlighted red changed correctness when the feature(s) were switched off — that feature is what fixes them.</p>}
      </div>
    </div>
  );
}
