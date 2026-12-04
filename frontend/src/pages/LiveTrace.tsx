import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { AnswerRecord, TraceEvent } from "../api/types";
import QuestionBatch from "../components/QuestionBatch";
import TraceEventCard, { Correct } from "../components/TraceEvent";
import TrustBadge from "../components/TrustBadge";
import { useAppState } from "../hooks/useAppState";
import { useTraceStream } from "../hooks/useTraceStream";

type ActiveBatch = { id: string; kind: "questions" | "ingest"; label: string; questions?: string[] };

function AddSource({ onDone }: { onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [id, setId] = useState("news_2");
  const [type, setType] = useState("news");
  const [err, setErr] = useState<string | null>(null);
  if (!open) return <button className="btn-ghost" onClick={() => setOpen(true)}>+ Add source</button>;
  return (
    <form
      className="mt-2 flex flex-wrap items-center gap-1"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          await api.addSource({ id, type });
          setOpen(false);
          setErr(null);
          onDone();
        } catch (x) {
          setErr(x instanceof Error ? x.message : String(x));
        }
      }}
    >
      <input className="input w-28" value={id} onChange={(e) => setId(e.target.value)} aria-label="source id" />
      <select className="input" value={type} onChange={(e) => setType(e.target.value)} aria-label="source type">
        {["official", "news", "forum", "other"].map((t) => <option key={t}>{t}</option>)}
      </select>
      <button className="btn-primary" type="submit">Add</button>
      <button className="btn-ghost" type="button" onClick={() => setOpen(false)}>Cancel</button>
      {err && <div className="w-full text-xs text-red-600">{err}</div>}
    </form>
  );
}

function InjectFalse({ onBatch, defaultSubject }: { onBatch: (b: ActiveBatch) => void; defaultSubject: string }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ source_id: "forum_1", subject: defaultSubject, relation: "CEO_OF", object: "Vikram Das", valid_from: "2026-10-15" });
  useEffect(() => {
    setF((x) => ({ ...x, subject: defaultSubject }));
  }, [defaultSubject]);
  const [err, setErr] = useState<string | null>(null);
  return (
    <div>
      <button className="btn-danger" onClick={() => setOpen(!open)} aria-expanded={open}>Inject false source</button>
      {open && (
        <form
          className="mt-2 grid grid-cols-2 gap-1 rounded-lg border border-red-200 bg-red-50 p-2"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              const r = await api.attack(f);
              setOpen(false);
              setErr(null);
              if (r.batch_id) onBatch({ id: r.batch_id, kind: "ingest", label: `Injected: ${f.source_id} says ${f.subject} ${f.relation} ${f.object}` });
            } catch (x) {
              setErr(x instanceof Error ? x.message : String(x));
            }
          }}
        >
          {(Object.keys(f) as (keyof typeof f)[]).map((k) => (
            <label key={k} className="text-[11px] text-slate-600">
              {k}
              <input className="input w-full" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
            </label>
          ))}
          <button className="btn-danger col-span-2" type="submit">Inject claim</button>
          {err && <div className="col-span-2 text-xs text-red-700">{err}</div>}
        </form>
      )}
    </div>
  );
}

/** New evidence: free text (live mode: Graphiti + LLM extract the facts) or one structured claim (offline). */
function AddEpisode({ onBatch, live, sourceIds }: { onBatch: (b: ActiveBatch) => void; live: boolean; sourceIds: string[] }) {
  const [open, setOpen] = useState(false);
  const [src, setSrc] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [text, setText] = useState("");
  const [c, setC] = useState({ s: "Acme", p: "HQ_IN", o: "Tech Park, Pune", valid_from: "2026-01-01", cue: "none" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const source = src || sourceIds[0] || "news_0";
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = live ? await api.episodeText(source, text, date) : await api.episodeClaim(source, c);
      setErr(null);
      setOpen(false);
      if (r.batch_id) onBatch({ id: r.batch_id, kind: "ingest", label: live ? `Episode from ${source} (${date})` : `${source}: ${c.s} ${c.p} ${c.o}` });
    } catch (x) {
      setErr(x instanceof Error ? x.message : String(x));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <button className="btn-ghost" onClick={() => setOpen(!open)} aria-expanded={open}>+ Add episode</button>
      {open && (
        <form className="mt-2 grid grid-cols-2 gap-1 rounded-lg border border-slate-200 bg-slate-50 p-2" onSubmit={submit}>
          <label className="text-[11px] text-slate-600">source
            <select className="input w-full" value={source} onChange={(e) => setSrc(e.target.value)}>
              {(sourceIds.length ? sourceIds : [source]).map((id) => <option key={id}>{id}</option>)}
            </select>
          </label>
          {live ? (
            <>
              <label className="text-[11px] text-slate-600">document date
                <input type="date" className="input w-full" value={date} onChange={(e) => setDate(e.target.value)} />
              </label>
              <label className="col-span-2 text-[11px] text-slate-600">text (Graphiti extracts the facts with the LLM)
                <textarea className="input h-24 w-full" value={text} onChange={(e) => setText(e.target.value)} placeholder="Acme appointed Priya Nair as CEO on 1 March 2026." />
              </label>
            </>
          ) : (
            (Object.keys(c) as (keyof typeof c)[]).map((k) => (
              <label key={k} className="text-[11px] text-slate-600">{k}
                {k === "cue" ? (
                  <select className="input w-full" value={c.cue} onChange={(e) => setC({ ...c, cue: e.target.value })}>
                    {["none", "update", "correction", "refine"].map((x) => <option key={x}>{x}</option>)}
                  </select>
                ) : <input className="input w-full" value={c[k]} onChange={(e) => setC({ ...c, [k]: e.target.value })} />}
              </label>
            ))
          )}
          <button className="btn-primary col-span-2" type="submit" disabled={busy || (live && !text.trim())}>{busy ? (live ? "Extracting…" : "Adding…") : "Ingest"}</button>
          {!live && <p className="col-span-2 text-[11px] text-slate-500">Offline mode takes structured claims; free text needs CHRONO_MODE=live.</p>}
          {err && <div className="col-span-2 text-xs text-red-700">{err}</div>}
        </form>
      )}
    </div>
  );
}

export default function LiveTrace() {
  const { health, sources, refresh, applyTrust } = useAppState();
  const ws = health?.workspace;
  const [active, setActive] = useState<ActiveBatch | null>(null);
  const [answers, setAnswers] = useState<AnswerRecord[]>([]);
  const [lastQ, setLastQ] = useState<{ id: string; questions: string[] } | null>(null);
  const [selected, setSelected] = useState(0);
  const [filterQ, setFilterQ] = useState<"all" | "selected">("all");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const onEvent = useCallback((e: TraceEvent) => {
    if (Object.keys(e.trust_changes ?? {}).length) applyTrust(e.trust_changes);
    if (e.stage === "BASELINE" && e.detail?.system === "LatestDocument" && e.batch_id) {
      void api.answers(e.batch_id).then((a) => setAnswers(a.answers));
    }
  }, [applyTrust]);
  const { events, status, error } = useTraceStream(active?.id ?? null, onEvent);

  useEffect(() => {
    if (status === "done" || status === "error") {
      void refresh();
      if (active?.kind === "questions") void api.answers(active.id).then((a) => setAnswers(a.answers));
    }
  }, [status, active, refresh]);
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [events.length]);

  const run = async (fn: () => Promise<ActiveBatch | null>) => {
    setBusy(true);
    setErr(null);
    try {
      const b = await fn();
      if (b) setActive(b);
    } catch (x) {
      setErr(x instanceof Error ? x.message : String(x));
    } finally {
      setBusy(false);
    }
  };

  const loadDemo = () => run(async () => {
    const r = await api.loadDemo();
    setAnswers([]);
    setLastQ(null);
    await refresh();
    return r.batch_id ? { id: r.batch_id, kind: "ingest", label: "Load Acme demo (15 claims)" } : null;
  });
  const runBatch = (qs: string[]) => run(async () => {
    const r = await api.runBatch(qs);
    setAnswers([]);
    setSelected(0);
    setLastQ({ id: r.batch_id, questions: qs });
    return { id: r.batch_id, kind: "questions", label: `Question batch (${qs.length})`, questions: qs };
  });

  const questions = lastQ?.questions ?? [];
  const qRunning = active?.kind === "questions" && active.id === lastQ?.id;
  const sel = answers.find((a) => a.question === questions[selected]) ?? answers[selected];
  const selQid = sel?.id;
  const shown = filterQ === "selected" && selQid ? events.filter((e) => e.question_id === selQid) : events;
  const llmThisBatch = events.filter((e) => e.llm_call).length;
  const running = status === "connecting" || status === "streaming" || status === "reconnecting";
  const defaultQs = useMemo(() => ws?.suggested_questions ?? [], [ws?.suggested_questions]);

  return (
    <div className="grid gap-4" style={{ gridTemplateColumns: "310px minmax(0,1fr) 340px" }}>
      {/* left column */}
      <div className="space-y-4">
        <div className="card">
          <h3 className="card-title">Knowledge sources · learned trust</h3>
          {sources.length === 0 && <p className="text-sm text-slate-500">No sources yet. Load the demo to start.</p>}
          <ul>
            {sources.map((s) => (
              <li key={s.id} className="flex items-center justify-between border-b border-slate-100 py-1.5 text-sm last:border-0">
                <span>{s.name ?? s.id} <span className="text-xs text-slate-400">({s.id})</span></span>
                <TrustBadge value={s.reliability} />
              </li>
            ))}
          </ul>
          <div className="mt-3 flex flex-wrap gap-2">
            <button className="btn-primary" onClick={loadDemo} disabled={busy}>Load demo</button>
            <AddSource onDone={refresh} />
          </div>
          <div className="mt-2">
            <InjectFalse defaultSubject={ws?.kind === "synthetic" ? "C00" : "Acme"} onBatch={(b) => run(async () => b)} />
          </div>
          <div className="mt-2">
            <AddEpisode live={ws?.mode === "live"} sourceIds={sources.map((x) => x.id)} onBatch={(b) => run(async () => b)} />
          </div>
          {err && <p className="mt-2 text-xs text-red-600">{err}</p>}
        </div>
        <QuestionBatch
          initial={defaultQs}
          running={running && active?.kind === "questions"}
          onRun={runBatch}
          selected={selected}
          onSelect={setSelected}
          status={(i) => {
            const a = answers.find((x) => x.question === questions[i]);
            if (a) return a.error ? "error" : "done";
            return qRunning && running ? "pending" : undefined;
          }}
        />
      </div>

      {/* centre: trace */}
      <div className="card min-h-[600px]">
        <div className="mb-2 flex items-center gap-2">
          <h3 className="text-sm font-semibold text-navy">Live trace{active ? ` · ${active.label}` : ""}</h3>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">{events.length} events</span>
          <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${running ? "bg-blue-100 text-blue-700" : status === "error" ? "bg-red-100 text-red-700" : "bg-slate-100 text-slate-500"}`}>{status}</span>
          {active?.kind === "questions" && (
            <label className="ml-auto flex items-center gap-1 text-xs text-slate-600">
              <input type="checkbox" checked={filterQ === "selected"} onChange={(e) => setFilterQ(e.target.checked ? "selected" : "all")} />
              only selected question
            </label>
          )}
        </div>
        {error && <p className="text-xs text-red-600">{error}</p>}
        {!active && (
          <div className="py-16 text-center text-sm text-slate-500">
            Press <b>Load demo</b> to ingest the Acme story and watch every decision, then <b>Run batch</b>.
          </div>
        )}
        <div>
          {shown.map((e) => <TraceEventCard key={e.id} e={e} />)}
          <div ref={bottom} />
        </div>
      </div>

      {/* right column */}
      <div className="space-y-4">
        <div className="card">
          <h3 className="card-title">Same question, side by side</h3>
          {!sel && <p className="text-sm text-slate-500">Run a batch to compare answers.</p>}
          {sel && (
            <div className="space-y-2 text-sm">
              <div className="text-xs text-slate-500">“{sel.question}”{sel.truth && <> · expected <b>{sel.truth.join(", ")}</b></>}</div>
              {sel.error && <div className="text-red-600">{sel.error}</div>}
              {sel.baselines && (Object.entries(sel.baselines) as [string, any][]).map(([k, b]) => (
                <div key={k} className="flex items-start justify-between gap-2 border-b border-slate-100 pb-1">
                  <span className="text-slate-600">{b.label}</span>
                  <span className="text-right"><span className="font-medium">{b.values.join(", ") || "no answer"}</span> <Correct ok={b.correct} /></span>
                </div>
              ))}
              {sel.chronograph && (
                <div className="flex items-start justify-between gap-2">
                  <b>ChronoGraph</b>
                  <span className="text-right"><span className="font-medium">{sel.chronograph.values.join(", ") || "no information"}</span> <Correct ok={sel.chronograph.correct} /></span>
                </div>
              )}
              {sel.chronograph && <p className="rounded-lg bg-slate-50 p-2 text-xs text-slate-700">{sel.chronograph.text}</p>}
            </div>
          )}
        </div>
        <div className="card">
          <h3 className="card-title">Batch status</h3>
          {questions.length === 0 && <p className="text-sm text-slate-500">No question batch yet.</p>}
          <ul className="text-sm">
            {questions.map((q, i) => {
              const a = answers.find((x) => x.question === q);
              return (
                <li key={i}>
                  <button className={`flex w-full items-center justify-between gap-2 border-b border-slate-100 py-1.5 text-left ${selected === i ? "font-semibold" : ""}`} onClick={() => setSelected(i)}>
                    <span className="truncate">{q}</span>
                    {a ? (a.error ? <span className="text-xs text-red-600">error</span> : <span className="shrink-0 text-xs">{a.chronograph?.values.slice(0, 2).join(", ")}{(a.chronograph?.values.length ?? 0) > 2 ? "…" : ""} <Correct ok={a.chronograph?.correct} /></span>) : <span className="text-xs text-slate-400">{qRunning && running ? "running" : "–"}</span>}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
        <div className="card">
          <h3 className="card-title">LLM calls (cost)</h3>
          <div className="text-2xl font-bold tabular-nums">{ws?.llm_calls.chronograph ?? 0} / {ws?.llm_calls.newest_wins ?? 0}</div>
          <div className="text-xs text-slate-500">conflict-handling LLM calls for all ingested claims: ChronoGraph / Graphiti-style (one per claim that meets an existing key)</div>
          <div className="mt-2 text-xs text-slate-500">LLM calls in the current trace: {llmThisBatch} (offline mode uses the deterministic LLM port)</div>
        </div>
      </div>
    </div>
  );
}
