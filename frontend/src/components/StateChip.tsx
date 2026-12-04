import type { EdgeState } from "../api/types";

export const STATE_STYLE: Record<EdgeState, { bg: string; fg: string; bar: string; label: string }> = {
  SUPPORTED: { bg: "bg-blue-100", fg: "text-blue-800", bar: "#2f6db3", label: "supported" },
  CONTESTED: { bg: "bg-amber-100", fg: "text-amber-800", bar: "#e0a106", label: "contested" },
  SUPERSEDED: { bg: "bg-slate-200", fg: "text-slate-600", bar: "#9aa3ad", label: "superseded" },
  RETRACTED: { bg: "bg-red-100", fg: "text-red-700 line-through", bar: "#c0392b", label: "retracted" },
  REFINED: { bg: "bg-teal-100", fg: "text-teal-800", bar: "#14998a", label: "refined" },
  REJECTED: { bg: "bg-rose-50", fg: "text-rose-500", bar: "#f1a9a3", label: "rejected" },
};

export default function StateChip({ state }: { state: EdgeState | string }) {
  const s = STATE_STYLE[state as EdgeState] ?? { bg: "bg-slate-100", fg: "text-slate-600", label: state };
  return <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-semibold ${s.bg} ${s.fg}`}>{state}</span>;
}
