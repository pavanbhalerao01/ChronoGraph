import { useEffect, useRef, useState } from "react";

export function trustClass(r: number): string {
  if (r >= 0.7) return "bg-green-100 text-green-800 ring-green-300";
  if (r >= 0.4) return "bg-slate-100 text-slate-700 ring-slate-300";
  return "bg-red-100 text-red-700 ring-red-300";
}

/** Learned reliability badge (green ≥ 0.7, grey 0.4–0.7, red < 0.4). Flashes and shows the delta when it changes. */
export default function TrustBadge({ value }: { value: number }) {
  const prev = useRef(value);
  const [delta, setDelta] = useState<number | null>(null);
  useEffect(() => {
    // ignore rounding noise between trace values (4 dp) and refreshed values
    if (Math.abs(prev.current - value) >= 5e-4) {
      setDelta(value - prev.current);
      prev.current = value;
      const t = window.setTimeout(() => setDelta(null), 2500);
      return () => window.clearTimeout(t);
    }
  }, [value]);
  return (
    <span className="inline-flex items-center gap-1">
      {delta !== null && (
        <span className={`text-[11px] font-semibold ${delta < 0 ? "text-red-600" : "text-green-700"}`}>
          {delta < 0 ? "▼" : "▲"} {Math.abs(delta).toFixed(3)}
        </span>
      )}
      <span
        className={`rounded-full px-2 py-0.5 text-xs font-bold tabular-nums ring-1 transition-all duration-500 ${trustClass(value)} ${delta !== null ? "scale-110 ring-2" : ""}`}
        title={`learned reliability ${value.toFixed(4)}`}
      >
        {value.toFixed(2)}
      </span>
    </span>
  );
}
