import { useCallback, useEffect, useMemo, useState } from "react";
import { Background, ReactFlow, type Edge as RFEdge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../api/client";
import type { AnswerRecord, EntityOut, TimelineEdge, TimelineOut } from "../api/types";
import StateChip, { STATE_STYLE } from "../components/StateChip";
import TimelineSvg, { addDays, daysBetween, type Arrow, type Group, type Marker } from "../components/TimelineSvg";
import { useAppState } from "../hooks/useAppState";

const ANSWERABLE = new Set(["SUPPORTED", "CONTESTED", "SUPERSEDED", "REFINED"]);
const validAt = (e: { valid_from: string; invalid_at: string | null }, t: string) => e.valid_from <= t && (!e.invalid_at || e.invalid_at > t);

function groupEdges(edges: TimelineEdge[]): Group[] {
  const by = new Map<string, TimelineEdge[]>();
  edges.forEach((e) => {
    const k = e.period != null ? `${e.p} · ${e.period}` : e.p;
    by.set(k, [...(by.get(k) ?? []), e]);
  });
  return [...by.entries()].map(([title, es]) => ({ title, edges: es }));
}

function AsOfGraph({ entity, edges, tq }: { entity: string; edges: TimelineEdge[]; tq: string }) {
  const live = edges.filter((e) => ANSWERABLE.has(e.state) && (e.p === "REVENUE" || validAt(e, tq)));
  const nodes: Node[] = [
    { id: "root", position: { x: 0, y: Math.max(0, (live.length - 1) * 28) }, data: { label: entity }, style: { background: "#14213d", color: "white", fontWeight: 700, borderRadius: 10, width: 120 } },
    ...live.map((e, i) => ({ id: e.id, position: { x: 260, y: i * 56 }, data: { label: `${e.o}${e.period ? ` (${e.period})` : ""}` }, style: { borderColor: STATE_STYLE[e.state].bar, borderWidth: 2, borderRadius: 10, fontSize: 11, width: 150 } })),
  ];
  const rfEdges: RFEdge[] = live.map((e) => ({ id: `r_${e.id}`, source: "root", target: e.id, label: e.p, style: { stroke: STATE_STYLE[e.state].bar, strokeWidth: 2 }, labelStyle: { fontSize: 9 } }));
  return (
    <div className="h-72 rounded-lg border border-slate-200">
      {live.length === 0 ? <p className="p-4 text-sm text-slate-500">No valid facts at {tq}.</p> : (
        <ReactFlow nodes={nodes} edges={rfEdges} fitView fitViewOptions={{ maxZoom: 1.1, padding: 0.2 }} nodesDraggable={false} nodesConnectable={false} proOptions={{ hideAttribution: true }}>
          <Background gap={16} color="#eef1f4" />
        </ReactFlow>
      )}
    </div>
  );
}

export default function Timeline() {
  const { health } = useAppState();
  const ws = health?.workspace;
  const [entities, setEntities] = useState<EntityOut[]>([]);
  const [entity, setEntity] = useState("");
  const [relation, setRelation] = useState("");
  const [data, setData] = useState<TimelineOut | null>(null);
  const [tq, setTq] = useState<string>("");
  const [sel, setSel] = useState<TimelineEdge | null>(null);
  const [hopQ, setHopQ] = useState("");
  const [hops, setHops] = useState<{ rec: AnswerRecord; g2: TimelineOut } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    void api.entities().then((es) => {
      setEntities(es);
      if (!es.find((x) => x.entity === entity)) setEntity(es.find((x) => x.entity === "Acme")?.entity ?? es[0]?.entity ?? "");
    });
  }, [ws?.n_claims, ws?.kind]);

  const load = useCallback(() => {
    if (!entity) return;
    api.timeline(entity, relation || undefined).then((d) => { setData(d); setErr(null); if (!tq) setTq(d.t_now); }).catch((e) => setErr(String(e)));
  }, [entity, relation, tq]);
  useEffect(() => {
    load();
  }, [entity, relation, ws?.n_claims]);

  useEffect(() => {
    if (!hopQ && ws?.suggested_questions) setHopQ(ws.suggested_questions.find((q) => /before joining/i.test(q)) ?? "");
  }, [ws?.suggested_questions, hopQ]);

  const showHops = async () => {
    setErr(null);
    try {
      const rec = await api.explain(hopQ);
      if (rec.error || !rec.chronograph || rec.chronograph.hops.length < 2) {
        setErr(rec.error ?? "this question has fewer than two hops");
        setHops(null);
        return;
      }
      const [h1, h2] = rec.chronograph.hops;
      setEntity(h1.entity);
      setRelation(h1.relation);
      setTq(h1.t);
      const g2 = await api.timeline(h2.entity, h2.relation);
      setHops({ rec, g2 });
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const tNow = data?.t_now ?? ws?.t_now ?? "2026-12-31";
  const start = "2016-01-01";
  const span = daysBetween(start, tNow);
  const groups = useMemo<Group[]>(() => {
    const g = data ? groupEdges(data.edges) : [];
    if (hops && data && hops.rec.chronograph!.hops[0].relation === relation) {
      const h2 = hops.rec.chronograph!.hops[1];
      g.push({ title: `hop 2 · ${h2.entity} ${h2.relation}`, edges: hops.g2.edges });
    }
    return g;
  }, [data, hops, relation]);
  const hopArtifacts = useMemo(() => {
    if (!hops || !data || hops.rec.chronograph!.hops[0].relation !== relation) return { markers: [] as Marker[], arrows: [] as Arrow[] };
    const [h1, h2] = hops.rec.chronograph!.hops;
    const last = groups.length - 1;
    const e1 = h1.chosen[0];
    return {
      markers: [{ t: h1.t, group: 0, label: `t1 = ${h1.t}` }, { t: h2.t, group: last, label: `t2 = ${h2.t} (${h2.time_fn})` }],
      arrows: e1 ? [{ fromEdge: e1.id, toGroup: last, t: h2.t, label: h2.time_fn }] : [],
    };
  }, [hops, data, relation, groups.length]);
  const nwAt = data?.newest_wins_edges.filter((e) => (relation ? e.p === relation : true) && validAt(e, tq || tNow)) ?? [];

  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-end gap-3">
        <label className="text-xs text-slate-600">Entity
          <select className="input block" value={entity} onChange={(e) => { setEntity(e.target.value); setHops(null); setSel(null); }}>
            {entities.map((e) => <option key={e.entity}>{e.entity}</option>)}
          </select>
        </label>
        <label className="text-xs text-slate-600">Relation
          <select className="input block" value={relation} onChange={(e) => { setRelation(e.target.value); setSel(null); }}>
            <option value="">all</option>
            {(entities.find((x) => x.entity === entity)?.relations ?? []).map((r) => <option key={r}>{r}</option>)}
          </select>
        </label>
        <label className="min-w-[320px] flex-1 text-xs text-slate-600">As-of (t_q): <b>{tq || tNow}</b>
          <input type="range" className="block w-full" min={0} max={span} value={daysBetween(start, tq || tNow)} onChange={(e) => setTq(addDays(start, Number(e.target.value)))} aria-label="as-of date" />
        </label>
        <div className="flex min-w-[380px] items-end gap-2">
          <label className="flex-1 text-xs text-slate-600">Two-hop question
            <input className="input block w-full" value={hopQ} onChange={(e) => setHopQ(e.target.value)} placeholder="Where did Acme's 2025 CEO work before joining?" />
          </label>
          <button className="btn-primary" onClick={showHops}>Show F4 hops</button>
          {hops && <button className="btn-ghost" onClick={() => setHops(null)}>Clear</button>}
        </div>
      </div>
      {err && <div className="card text-sm text-red-600">{err}</div>}
      {!entities.length && <div className="card text-sm text-slate-500">No facts yet. Load the demo on the Live Trace tab.</div>}
      {data && (
        <div className="grid gap-4" style={{ gridTemplateColumns: "minmax(0,1fr) 340px" }}>
          <div className="card overflow-x-auto">
            <div className="mb-2 flex flex-wrap gap-2 text-[11px]">
              {Object.keys(STATE_STYLE).map((s) => <StateChip key={s} state={s} />)}
              <span className="text-slate-500">· dashed line = t_q · purple = F4 hop times</span>
            </div>
            <TimelineSvg groups={groups} tNow={tNow} tq={tq || tNow} selected={sel?.id} onSelect={setSel} markers={hopArtifacts.markers} arrows={hopArtifacts.arrows} />
            {hops && (
              <p className="mt-2 rounded-lg bg-purple-50 p-2 text-xs text-purple-900">
                Hop 1 reads {hops.rec.chronograph!.hops[0].relation} at t1 and picks <b>{hops.rec.chronograph!.hops[0].chosen[0]?.o}</b> (started {hops.rec.chronograph!.hops[0].chosen[0]?.valid_from}).
                Hop 2 reads {hops.rec.chronograph!.hops[1].relation} at t2 = day before that start → <b>{hops.rec.chronograph!.values.join(", ")}</b>.
                Newest-wins uses one global time and answers <b>{hops.rec.baselines?.NewestWins.values.join(", ") || "nothing"}</b>.
              </p>
            )}
          </div>
          <div className="space-y-4">
            <div className="card">
              <h3 className="card-title">Selected edge</h3>
              {!sel && <p className="text-sm text-slate-500">Click a bar.</p>}
              {sel && (
                <dl className="grid grid-cols-[110px_1fr] gap-y-1 text-xs">
                  <dt className="text-slate-500">fact</dt><dd>({sel.s})-[{sel.p}{sel.period ? ` {period: ${sel.period}}` : ""}]→({sel.o})</dd>
                  <dt className="text-slate-500">state</dt><dd><StateChip state={sel.state} /></dd>
                  <dt className="text-slate-500">change type</dt><dd>{sel.change_type ?? "–"}</dd>
                  <dt className="text-slate-500">valid</dt><dd>{sel.valid_from} → {sel.invalid_at ?? "open"}</dd>
                  <dt className="text-slate-500">belief</dt><dd>{sel.belief.toFixed(3)}</dd>
                  <dt className="text-slate-500">sources</dt><dd>{sel.sources.map((s) => `${s.id} (r=${s.reliability.toFixed(2)})`).join(", ")}</dd>
                  {sel.corrected_by && <><dt className="text-slate-500">corrected by</dt><dd>{sel.corrected_by}</dd></>}
                  {sel.refined_by && <><dt className="text-slate-500">refined by</dt><dd>{sel.refined_by}</dd></>}
                  <dt className="text-slate-500">edge id</dt><dd className="font-mono">{sel.id} (tx {sel.created})</dd>
                </dl>
              )}
            </div>
            <div className="card">
              <h3 className="card-title">Graph as of {tq || tNow}</h3>
              <AsOfGraph entity={data.entity} edges={data.edges} tq={tq || tNow} />
              <p className="mt-2 text-xs text-slate-500">Newest-wins (Graphiti-style) believes at this date: {nwAt.map((e) => `${e.p} ${e.o}`).join("; ") || "nothing"}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
