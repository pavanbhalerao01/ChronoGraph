import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, LineChart, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "../api/client";
import type { EvalJob, EvalResults } from "../api/types";

// Reference categorical palette, assigned to entities in fixed order (never by rank).
const SYS_COLOR: Record<string, string> = {
  ChronoGraph: "#257de0",
  NewestWins: "#f47230",
  LatestDocument: "#00b894",
  UniformTrust: "#f2a600",
  LearnedFromUniform: "#ee7fac",
};
const SYS_LABEL: Record<string, string> = {
  ChronoGraph: "ChronoGraph",
  NewestWins: "Newest-wins (Graphiti-style)",
  LatestDocument: "Latest-doc (vector RAG)",
  UniformTrust: "Uniform trust (r=0.6)",
  LearnedFromUniform: "Learned from uniform prior",
};
const TYPES = ["current_ceo", "asof_ceo", "multihop", "board", "hq", "revenue", "overall"];
const TYPE_LABEL: Record<string, string> = {
  current_ceo: "Current CEO", asof_ceo: "As-of CEO", multihop: "Multi-hop", board: "Board", hq: "HQ", revenue: "Revenue", overall: "Overall",
};
const INK = "#475569";
const GRID = "#e2e8f0";
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${(v * 100).toFixed(1)}%`);
const axis = { stroke: GRID, tick: { fill: INK, fontSize: 11 } };

function Card({ title, sub, children, table }: { title: string; sub?: string; children: ReactNode; table?: { head: string[]; rows: (string | number)[][] } }) {
  return (
    <div className="card">
      <h3 className="text-sm font-semibold text-navy">{title}</h3>
      {sub && <p className="mb-2 text-xs text-slate-500">{sub}</p>}
      {children}
      {table && (
        <details className="mt-2 text-xs">
          <summary className="cursor-pointer text-slate-500 hover:text-navy">Table view</summary>
          <table className="mt-1 w-full tabular-nums">
            <thead><tr>{table.head.map((h) => <th key={h} className="border-b border-slate-200 px-1 py-0.5 text-left font-semibold text-slate-600">{h}</th>)}</tr></thead>
            <tbody>{table.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="border-b border-slate-100 px-1 py-0.5">{c}</td>)}</tr>)}</tbody>
          </table>
        </details>
      )}
    </div>
  );
}

function Tile({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="card">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="text-3xl font-bold tabular-nums text-slate-900">{value}</div>
      <div className="text-xs text-slate-500">{sub}</div>
    </div>
  );
}

function RunButton({ onDone }: { onDone: () => void }) {
  const [job, setJob] = useState<EvalJob | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!job || job.status !== "running") return;
    const t = window.setInterval(async () => {
      const j = await api.evalJob(job.id);
      setJob(j);
      if (j.status !== "running") {
        window.clearInterval(t);
        onDone();
      }
    }, 1000);
    return () => window.clearInterval(t);
  }, [job, onDone]);
  return (
    <div className="flex items-center gap-3">
      <button className="btn-primary" disabled={job?.status === "running"} onClick={async () => {
        setErr(null);
        try { setJob(await api.evalRun(undefined, [1, 2, 3, 4, 5])); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
      }}>
        {job?.status === "running" ? "Running evaluation…" : "Run evaluation"}
      </button>
      {job && <span className="text-xs text-slate-500">{job.status === "running" ? job.log[job.log.length - 1] ?? "starting…" : job.status}{job.error ? `: ${job.error}` : ""}</span>}
      {err && <span className="text-xs text-red-600">{err}</span>}
    </div>
  );
}

function heat(v: number): string {
  // single-hue sequential ramp (light -> dark blue) for accuracy 0..1
  const steps = ["#eef5fd", "#cfe2f9", "#a6c9f2", "#73a8e8", "#4a8be0", "#257de0", "#1a5fb0", "#0f427e"];
  return steps[Math.min(steps.length - 1, Math.floor(v * steps.length))];
}

export default function Results() {
  const [res, setRes] = useState<EvalResults | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    api.evalResults().then(setRes).catch((e) => setErr(String(e)));
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  if (err) return <div className="card text-sm text-red-600">{err}</div>;
  if (!res) return <div className="card text-sm text-slate-500">Loading results…</div>;
  if (!res.available) {
    return (
      <div className="card py-12 text-center">
        <h3 className="text-lg font-semibold text-navy">No evaluation results yet</h3>
        <p className="mx-auto my-3 max-w-xl text-sm text-slate-500">
          This page only shows numbers produced by <code>python -m app.eval.run_all</code> in this repository. Run it from the
          command line or press the button (5 seeds, all 8 experiments, about 30–60 seconds).
        </p>
        <div className="flex justify-center"><RunButton onDone={load} /></div>
      </div>
    );
  }
  const X = res.experiments;
  const main = X.main?.data;
  const abl = X.ablation?.data;
  const sweep = X.attack_sweep?.data;
  const cal = X.calibration?.data;
  const scal = X.scaling?.data;
  const f5 = X.f5?.data;
  const noise = X.noise_sweeps?.data;
  const sens = X.sensitivity?.data;
  const metas = Object.values(res.index);
  const latest = metas.map((m) => m.timestamp).sort().at(-1);
  const commits = [...new Set(metas.map((m) => m.git_commit ?? "?"))].join(", ");
  const systems = main ? Object.keys(main.systems) : [];
  const m = (sys: string, k: string) => main?.systems[sys]?.acc[k]?.mean as number | undefined;

  const accRows = TYPES.map((t) => ({ type: TYPE_LABEL[t], ...Object.fromEntries(systems.map((s) => [s, m(s, t)])) }));
  const sweepRows = sweep ? Object.entries(sweep.rows as Record<string, any>).map(([fr, r]) => ({ fr: Number(fr), ...Object.fromEntries(["NewestWins", "LatestDocument", "ChronoGraph"].map((s) => [s, r[s]?.mean])) })) : [];
  const calRows = cal ? (cal.pooled.bins as any[]).filter((b) => b.n > 0).map((b) => ({ bin: b.bin, conf: b.conf, acc: b.acc, n: b.n })) : [];
  const scalRows = scal ? (scal.rows as any[]).map((r) => ({ n: r.n_companies, claims: r.n_claims, NewestWins: r.NewestWins.llm_calls, ChronoGraph: r.ChronoGraph.llm_calls, cgAcc: r.ChronoGraph.overall, us: r.ChronoGraph.us_per_claim, mem: r.ChronoGraph.peak_mem_mb })) : [];
  const trustRows = cal ? Object.entries(cal.trust as Record<string, any>).map(([sid, t]) => ({ sid, prior: t.prior, learned: t.learned, acc: t.true_accuracy })) : [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm text-slate-600">
          Results from <code>run_all</code> · last written {latest?.replace("T", " ")} UTC · commit {commits} · seeds {metas[0]?.seeds.join(", ")}
        </div>
        <RunButton onDone={load} />
      </div>

      {main && (
        <div className="grid grid-cols-4 gap-4">
          <Tile label="Overall accuracy (5-seed mean)" value={pct(m("ChronoGraph", "overall"))} sub={`vs ${pct(m("NewestWins", "overall"))} newest-wins · ${pct(m("LatestDocument", "overall"))} latest-doc`} />
          <Tile label="Multi-hop accuracy" value={pct(m("ChronoGraph", "multihop"))} sub={`vs ${pct(m("NewestWins", "multihop"))} newest-wins (one global time)`} />
          <Tile label="True CEO kept under attack" value={pct(main.systems.ChronoGraph.attack_retention.mean)} sub={`vs ${pct(main.systems.NewestWins.attack_retention.mean)} newest-wins on attacked companies`} />
          <Tile label="Conflict LLM calls (mean per run)" value={main.systems.ChronoGraph.llm_calls.mean.toFixed(0)} sub={`vs ${main.systems.NewestWins.llm_calls.mean.toFixed(0)} newest-wins`} />
        </div>
      )}

      <div className="grid grid-cols-2 gap-4">
        {main && (
          <Card title="Accuracy by question type" sub="Mean over seeds; hover for values"
            table={{ head: ["Type", ...systems.map((s) => SYS_LABEL[s])], rows: accRows.map((r: any) => [r.type, ...systems.map((s) => pct(r[s]))]) }}>
            <ResponsiveContainer width="100%" height={280}>
              <BarChart data={accRows} barGap={2} barCategoryGap="18%">
                <CartesianGrid vertical={false} stroke={GRID} />
                <XAxis dataKey="type" {...axis} />
                <YAxis domain={[0, 1]} tickFormatter={(v) => `${v * 100}%`} {...axis} />
                <Tooltip formatter={(v: any, n: any) => [pct(v), SYS_LABEL[n] ?? n]} />
                <Legend formatter={(n: string) => <span style={{ color: INK }}>{SYS_LABEL[n] ?? n}</span>} />
                {systems.map((s) => <Bar isAnimationActive={false} key={s} dataKey={s} fill={SYS_COLOR[s]} radius={[4, 4, 0, 0]} />)}
              </BarChart>
            </ResponsiveContainer>
          </Card>
        )}
        {sweep && (
          <Card title="Attack sweep: current-CEO accuracy vs share of attacked companies" sub={`false_rate on x; seeds ${sweep.seeds.join(", ")}`}
            table={{ head: ["false_rate", "Newest-wins", "Latest-doc", "ChronoGraph"], rows: sweepRows.map((r: any) => [r.fr, pct(r.NewestWins), pct(r.LatestDocument), pct(r.ChronoGraph)]) }}>
            <ResponsiveContainer width="100%" height={280}>
              <LineChart data={sweepRows}>
                <CartesianGrid vertical={false} stroke={GRID} />
                <XAxis dataKey="fr" {...axis} />
                <YAxis domain={[0, 1]} tickFormatter={(v) => `${v * 100}%`} {...axis} />
                <Tooltip formatter={(v: any, n: any) => [pct(v), SYS_LABEL[n] ?? n]} labelFormatter={(l) => `false_rate ${l}`} />
                <Legend formatter={(n: string) => <span style={{ color: INK }}>{SYS_LABEL[n] ?? n}</span>} />
                {["NewestWins", "LatestDocument", "ChronoGraph"].map((s) => <Line isAnimationActive={false} key={s} dataKey={s} stroke={SYS_COLOR[s]} strokeWidth={2} dot={{ r: 4 }} />)}
              </LineChart>
            </ResponsiveContainer>
          </Card>
        )}
        {abl && (
          <Card title="Ablation: accuracy by question type (5-seed mean)" sub="Darker = higher accuracy. −F1..−F4 switch off one feature each."
            table={{ head: ["Variant", ...TYPES.map((t) => TYPE_LABEL[t]), "LLM calls"], rows: Object.entries(abl.variants as Record<string, any>).map(([v, d]) => [v, ...TYPES.map((t) => pct(d.acc[t].mean)), d.llm_calls.mean.toFixed(1)]) }}>
            <table className="w-full text-xs tabular-nums">
              <thead><tr><th className="text-left text-slate-500">Variant</th>{TYPES.map((t) => <th key={t} className="px-1 text-slate-500">{TYPE_LABEL[t]}</th>)}<th className="text-slate-500">LLM</th></tr></thead>
              <tbody>
                {Object.entries(abl.variants as Record<string, any>).map(([v, d]) => (
                  <tr key={v}>
                    <td className="py-0.5 font-semibold">{v}</td>
                    {TYPES.map((t) => {
                      const val = d.acc[t].mean as number;
                      return <td key={t} className="p-[1px]"><div title={`${v} · ${TYPE_LABEL[t]}: ${pct(val)}`} className="rounded py-1.5 text-center" style={{ background: heat(val), color: val > 0.6 ? "#fff" : "#1e293b" }}>{(val * 100).toFixed(0)}</div></td>;
                    })}
                    <td className="text-center">{d.llm_calls.mean.toFixed(0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )}
        {cal && (
          <Card title="Calibration of belief on disputed CEO edges" sub={`Pooled over seeds · n = ${cal.pooled.n} · ECE ${cal.pooled.ece?.toFixed(3)} · Brier ${cal.pooled.brier?.toFixed(3)} · dashed line = perfect calibration`}
            table={{ head: ["Belief bin", "n", "mean belief", "fraction correct"], rows: calRows.map((r) => [r.bin, r.n, r.conf.toFixed(3), r.acc.toFixed(3)]) }}>
            <ResponsiveContainer width="100%" height={260}>
              <ComposedChart data={calRows}>
                <CartesianGrid vertical={false} stroke={GRID} />
                <XAxis dataKey="conf" type="number" domain={[0, 1]} ticks={[0, 0.2, 0.4, 0.6, 0.8, 1]} tickFormatter={(v) => v.toFixed(1)} {...axis} label={{ value: "mean belief in bin", position: "insideBottom", offset: -2, fill: INK, fontSize: 11 }} />
                <YAxis domain={[0, 1]} {...axis} />
                <Tooltip formatter={(v: any, n: any) => [typeof v === "number" ? v.toFixed(3) : v, n === "acc" ? "fraction correct" : n]} labelFormatter={(l) => `mean belief ${Number(l).toFixed(3)}`} />
                <Line data={[{ conf: 0, ideal: 0 }, { conf: 1, ideal: 1 }]} dataKey="ideal" stroke="#94a3b8" strokeDasharray="4 4" dot={false} legendType="none" isAnimationActive={false} />
                <Scatter isAnimationActive={false} dataKey="acc" fill="#257de0" name="fraction correct" />
              </ComposedChart>
            </ResponsiveContainer>
          </Card>
        )}
        {scal && (
          <Card title="Conflict LLM calls vs graph size" sub={`seed ${scal.seed}; x = number of companies (log scale on y)`}
            table={{ head: ["companies", "claims", "Newest-wins calls", "ChronoGraph calls", "ChronoGraph acc", "µs/claim", "peak MB"], rows: scalRows.map((r) => [r.n, r.claims, r.NewestWins, r.ChronoGraph, pct(r.cgAcc), r.us.toFixed(1), r.mem.toFixed(1)]) }}>
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={scalRows}>
                <CartesianGrid vertical={false} stroke={GRID} />
                <XAxis dataKey="n" {...axis} />
                <YAxis scale="log" domain={["auto", "auto"]} allowDataOverflow {...axis} />
                <Tooltip formatter={(v: any, n: any) => [v.toLocaleString(), SYS_LABEL[n] ?? n]} labelFormatter={(l) => `${l} companies`} />
                <Legend formatter={(n: string) => <span style={{ color: INK }}>{SYS_LABEL[n] ?? n}</span>} />
                {["NewestWins", "ChronoGraph"].map((s) => <Line isAnimationActive={false} key={s} dataKey={s} stroke={SYS_COLOR[s]} strokeWidth={2} dot={{ r: 4 }} />)}
              </LineChart>
            </ResponsiveContainer>
          </Card>
        )}
        {cal && (
          <Card title={`Learned source trust (seed ${cal.trust_seed})`} sub="Prior vs learned reliability per source; true accuracy is the generator's hidden parameter"
            table={{ head: ["source", "prior", "learned", "true accuracy"], rows: trustRows.map((r) => [r.sid, r.prior.toFixed(2), r.learned.toFixed(3), r.acc.toFixed(2)]) }}>
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={trustRows} barGap={2}>
                <CartesianGrid vertical={false} stroke={GRID} />
                <XAxis dataKey="sid" {...axis} interval={0} angle={-30} textAnchor="end" height={50} />
                <YAxis domain={[0, 1]} {...axis} />
                <Tooltip formatter={(v: any, n: any) => [v.toFixed(3), n]} />
                <Legend formatter={(n: string) => <span style={{ color: INK }}>{n}</span>} />
                <Bar isAnimationActive={false} dataKey="prior" fill="#a6c9f2" radius={[4, 4, 0, 0]} />
                <Bar isAnimationActive={false} dataKey="learned" fill="#257de0" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </Card>
        )}
        {f5 && (
          <Card title="F5: summary refreshes over the final 12 monthly batches" sub={`Dirty-only ${f5.dirty_refreshes} vs full rebuild ${f5.full_refreshes} (prototype definition: ${f5.dirty_refreshes_new_edge_only})`}
            table={{ head: ["month", "claims", "dirty refreshes", "full rebuild"], rows: (f5.batches as any[]).map((b) => [b.month, b.claims, b.dirty_state_aware, b.full]) }}>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={f5.batches} barGap={2}>
                <CartesianGrid vertical={false} stroke={GRID} />
                <XAxis dataKey="month" {...axis} />
                <YAxis {...axis} />
                <Tooltip />
                <Legend formatter={(n: string) => <span style={{ color: INK }}>{n === "full" ? "full rebuild" : "dirty-only"}</span>} />
                <Bar isAnimationActive={false} dataKey="full" fill="#a6c9f2" radius={[4, 4, 0, 0]} />
                <Bar isAnimationActive={false} dataKey="dirty_state_aware" fill="#257de0" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </Card>
        )}
        {noise && (
          <Card title="Robustness to news noise and late documents (overall accuracy)" sub="seeds 1–3">
            {(["news_accuracy", "late_rate"] as const).map((k) => (
              <table key={k} className="mb-2 w-full text-xs tabular-nums">
                <thead><tr><th className="text-left text-slate-500">{k}</th>{["NewestWins", "LatestDocument", "ChronoGraph"].map((s) => <th key={s} className="text-right text-slate-500">{SYS_LABEL[s]}</th>)}</tr></thead>
                <tbody>{Object.entries(noise[k].rows as Record<string, any>).map(([v, r]) => <tr key={v} className="border-t border-slate-100"><td>{v}</td>{["NewestWins", "LatestDocument", "ChronoGraph"].map((s) => <td key={s} className="text-right">{pct(r[s]?.mean)}</td>)}</tr>)}</tbody>
              </table>
            ))}
          </Card>
        )}
        {sens && (
          <Card title="Sensitivity of ChronoGraph (overall accuracy, 5-seed mean)" sub="θ_h/θ_ℓ thresholds, prior strength k, cue drop rate">
            <table className="w-full text-xs tabular-nums">
              <tbody>
                {(["theta", "prior_k", "cue_drop"] as const).map((k) => (sens[k] as any[]).map((r) => (
                  <tr key={k + r.label} className="border-t border-slate-100"><td className="text-slate-500">{k}</td><td>{r.label}</td><td className="text-right">{pct(r.acc.overall.mean)}</td><td className="text-right text-slate-500">± {(r.acc.overall.sd * 100).toFixed(1)}</td></tr>
                )))}
              </tbody>
            </table>
          </Card>
        )}
        {main && (
          <Card title="McNemar exact test vs ChronoGraph (seed 7)" sub="Questions only ChronoGraph got right vs only the other system got right">
            <table className="w-full text-xs tabular-nums">
              <thead><tr><th className="text-left text-slate-500">comparison</th><th className="text-right text-slate-500">CG only</th><th className="text-right text-slate-500">other only</th><th className="text-right text-slate-500">p (two-sided)</th></tr></thead>
              <tbody>{Object.entries(main.mcnemar_seed7 as Record<string, any>).map(([k, v]) => <tr key={k} className="border-t border-slate-100"><td>{k.replace("ChronoGraph_vs_", "vs ")}</td><td className="text-right">{v.a_only}</td><td className="text-right">{v.b_only}</td><td className="text-right">{Number(v.p).toExponential(2)}</td></tr>)}</tbody>
            </table>
          </Card>
        )}
      </div>
    </div>
  );
}
