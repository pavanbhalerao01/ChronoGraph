import { useEffect, useState } from "react";
import { STATE_STYLE } from "./StateChip";
import type { EdgeState } from "../api/types";

/** Horizontal belief bar that animates from 0 (or its previous value) to the new belief. */
export default function BeliefBar({ label, value, state, sub }: { label: string; value: number; state?: EdgeState; sub?: string }) {
  const [w, setW] = useState(0);
  useEffect(() => {
    const id = requestAnimationFrame(() => setW(value));
    return () => cancelAnimationFrame(id);
  }, [value]);
  const color = state ? STATE_STYLE[state]?.bar ?? "#2f6db3" : "#2f6db3";
  return (
    <div className="my-1">
      <div className="flex justify-between text-xs">
        <span className="font-medium">{label}{sub && <span className="ml-1 font-normal text-slate-500">{sub}</span>}</span>
        <span className="tabular-nums text-slate-600">{value.toFixed(2)}</span>
      </div>
      <div className="h-2 rounded-full bg-slate-100 overflow-hidden" role="meter" aria-valuenow={value} aria-valuemin={0} aria-valuemax={1} aria-label={`belief ${label}`}>
        <div className="h-full rounded-full transition-[width] duration-700 ease-out" style={{ width: `${Math.max(0, Math.min(1, w)) * 100}%`, background: color }} />
      </div>
    </div>
  );
}
