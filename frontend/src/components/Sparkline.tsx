export default function Sparkline({ values, width = 90, height = 22 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return <span className="text-[11px] text-slate-400">no changes yet</span>;
  const lo = Math.min(...values) - 0.01, hi = Math.max(...values) + 0.01;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * width},${2 + (height - 4) * (1 - (v - lo) / (hi - lo))}`);
  const last = values[values.length - 1];
  const color = last >= 0.7 ? "#1e8a3c" : last >= 0.4 ? "#64748b" : "#c0392b";
  return (
    <svg width={width} height={height} aria-label={`reliability history ${values.map((v) => v.toFixed(2)).join(", ")}`}>
      <polyline fill="none" stroke={color} strokeWidth={1.6} points={pts.join(" ")} />
    </svg>
  );
}
