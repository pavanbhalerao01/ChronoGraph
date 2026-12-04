import { useMemo, useState } from "react";
import type { TimelineEdge } from "../api/types";
import { STATE_STYLE } from "./StateChip";

export interface Group { title: string; edges: TimelineEdge[] }
export interface Marker { t: string; group: number; label: string }
export interface Arrow { fromEdge: string; toGroup: number; t: string; label: string }

const DAY = 86400000;
const ms = (iso: string) => Date.parse(iso + "T00:00:00Z");
const LABEL_W = 170;
const ROW = 26;
const HEAD = 22;

interface Props {
  groups: Group[];
  tNow: string;
  tq?: string;
  markers?: Marker[];
  arrows?: Arrow[];
  selected?: string | null;
  onSelect?: (e: TimelineEdge) => void;
  width?: number;
}

/** Horizontal fact timeline: one bar per edge, coloured by state, with an as-of line and optional hop arrows. */
export default function TimelineSvg({ groups, tNow, tq, markers = [], arrows = [], selected, onSelect, width = 860 }: Props) {
  const [hover, setHover] = useState<{ e: TimelineEdge; x: number; y: number } | null>(null);
  const all = groups.flatMap((g) => g.edges);
  const y0 = Math.min(2016, ...all.map((e) => Number(e.valid_from.slice(0, 4))));
  const y1 = Number(tNow.slice(0, 4)) + 1;
  const t0 = Date.UTC(y0, 0, 1), t1 = Date.UTC(y1, 0, 1);
  const plotW = width - LABEL_W - 36;
  const x = (iso: string) => LABEL_W + ((Math.min(Math.max(ms(iso), t0), t1) - t0) / (t1 - t0)) * plotW;

  // vertical layout
  const layout = useMemo(() => {
    const rows: { kind: "head" | "edge"; g: number; e?: TimelineEdge; title?: string; y: number }[] = [];
    let y = 28;
    groups.forEach((g, gi) => {
      rows.push({ kind: "head", g: gi, title: g.title, y });
      y += HEAD;
      g.edges.forEach((e) => {
        rows.push({ kind: "edge", g: gi, e, y });
        y += ROW;
      });
      y += 8;
    });
    return { rows, height: y + 4 };
  }, [groups]);
  const groupSpan = (gi: number) => {
    const r = layout.rows.filter((x) => x.g === gi);
    return [r[0]?.y ?? 0, (r[r.length - 1]?.y ?? 0) + ROW];
  };
  const edgeY = (id: string) => layout.rows.find((r) => r.e?.id === id)?.y;
  const years = Array.from({ length: y1 - y0 + 1 }, (_, i) => y0 + i);

  return (
    <div className="relative">
      <svg width={width} height={layout.height} role="img" aria-label="fact timeline" className="select-none">
        <defs>
          <marker id="arrowhead" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
            <path d="M0,0 L8,4 L0,8 z" fill="#7c3aed" />
          </marker>
        </defs>
        {years.map((yr) => (
          <g key={yr}>
            <line x1={x(`${yr}-01-01`)} x2={x(`${yr}-01-01`)} y1={18} y2={layout.height} stroke="#eef1f4" />
            <text x={x(`${yr}-01-01`) + 2} y={12} fontSize={10} fill="#64748b">{yr}</text>
          </g>
        ))}
        {layout.rows.map((r, i) =>
          r.kind === "head" ? (
            <text key={i} x={4} y={r.y + 14} fontSize={11} fontWeight={700} fill="#14213d">{r.title}</text>
          ) : (() => {
            const e = r.e!;
            const st = STATE_STYLE[e.state];
            const xa = x(e.valid_from);
            const xb = Math.max(xa + 3, x(e.invalid_at ?? tNow));
            const yy = r.y + 6;
            const sel = selected === e.id;
            return (
              <g key={e.id} className="cursor-pointer" tabIndex={0} role="button" aria-label={`${e.o} ${e.state} from ${e.valid_from} to ${e.invalid_at ?? "now"}`}
                onClick={() => onSelect?.(e)} onKeyDown={(k) => k.key === "Enter" && onSelect?.(e)}
                onMouseEnter={() => setHover({ e, x: xb, y: r.y })} onMouseLeave={() => setHover(null)}>
                <text x={LABEL_W - 6} y={yy + 10} fontSize={11} textAnchor="end" fill={e.state === "REJECTED" || e.state === "RETRACTED" ? "#94a3b8" : "#1e293b"}
                  textDecoration={e.state === "RETRACTED" ? "line-through" : undefined}>
                  {e.o.length > 24 ? e.o.slice(0, 23) + "…" : e.o}{e.period ? ` (${e.period})` : ""}
                </text>
                <rect x={xa} y={yy} width={xb - xa} height={14} rx={4} fill={st.bar} opacity={e.state === "REJECTED" ? 0.7 : 1}
                  stroke={sel ? "#14213d" : "white"} strokeWidth={sel ? 2 : 1} />
                {e.state === "RETRACTED" && <line x1={xa} x2={xb} y1={yy + 7} y2={yy + 7} stroke="white" strokeWidth={2} />}
                {e.state === "CONTESTED" && <rect x={xa} y={yy} width={xb - xa} height={14} rx={4} fill="none" stroke="#7a5a00" strokeDasharray="3 2" />}
                {!e.invalid_at && e.state !== "RETRACTED" && e.state !== "REJECTED" && <path d={`M${xb},${yy} l6,7 l-6,7`} fill={st.bar} />}
              </g>
            );
          })(),
        )}
        {tq && (
          <g>
            <line x1={x(tq)} x2={x(tq)} y1={18} y2={layout.height} stroke="#14213d" strokeWidth={1.5} strokeDasharray="5 3" />
            <text x={x(tq) + 3} y={layout.height - 4} fontSize={10} fill="#14213d">t_q {tq}</text>
          </g>
        )}
        {markers.map((m, i) => {
          const [ya, yb] = groupSpan(m.group);
          return (
            <g key={i}>
              <line x1={x(m.t)} x2={x(m.t)} y1={ya} y2={yb} stroke="#7c3aed" strokeWidth={2} />
              <text x={x(m.t) + 3} y={ya + 12} fontSize={10} fontWeight={700} fill="#7c3aed">{m.label}</text>
            </g>
          );
        })}
        {arrows.map((a, i) => {
          const ey = edgeY(a.fromEdge);
          const e = all.find((z) => z.id === a.fromEdge);
          if (ey === undefined || !e) return null;
          const [ya] = groupSpan(a.toGroup);
          const sx = x(e.valid_from), sy = ey + 13, tx = x(a.t), ty = ya + 18;
          return (
            <g key={i}>
              <path d={`M${sx},${sy} C${sx},${(sy + ty) / 2} ${tx},${(sy + ty) / 2} ${tx},${ty}`} fill="none" stroke="#7c3aed" strokeWidth={2} markerEnd="url(#arrowhead)" />
              <text x={(sx + tx) / 2 + 4} y={(sy + ty) / 2} fontSize={10} fill="#7c3aed">{a.label}</text>
            </g>
          );
        })}
      </svg>
      {hover && (
        <div className="pointer-events-none absolute z-10 w-64 rounded-lg border border-slate-200 bg-white p-2 text-xs shadow-lg"
          style={{ left: Math.min(hover.x + 8, width - 260), top: hover.y + 22 }}>
          <div className="font-semibold">{hover.e.s} {hover.e.p} {hover.e.o}</div>
          <div>{hover.e.valid_from} → {hover.e.invalid_at ?? "open"} · <b>{hover.e.state}</b></div>
          <div>belief {hover.e.belief.toFixed(3)}{hover.e.change_type ? ` · change: ${hover.e.change_type}` : ""}</div>
          <div className="mt-1 text-slate-600">sources: {hover.e.sources.map((s) => `${s.id} (r=${s.reliability.toFixed(2)})`).join(", ")}</div>
        </div>
      )}
    </div>
  );
}

export const daysBetween = (a: string, b: string) => Math.round((ms(b) - ms(a)) / DAY);
export const addDays = (a: string, n: number) => new Date(ms(a) + n * DAY).toISOString().slice(0, 10);
