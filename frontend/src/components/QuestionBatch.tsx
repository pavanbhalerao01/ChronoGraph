import { useEffect, useState } from "react";

interface Props {
  initial: string[];
  running: boolean;
  onRun: (questions: string[]) => void;
  selected?: number;
  onSelect?: (i: number) => void;
  status?: (i: number) => "pending" | "done" | "error" | undefined;
}

/** Editable list of questions with a Run button. */
export default function QuestionBatch({ initial, running, onRun, selected, onSelect, status }: Props) {
  const [qs, setQs] = useState<string[]>(initial);
  useEffect(() => {
    setQs(initial);
  }, [initial]);
  const valid = qs.map((q) => q.trim()).filter(Boolean);
  return (
    <div className="card">
      <h3 className="card-title">Question batch ({valid.length})</h3>
      <div className="space-y-1.5">
        {qs.map((q, i) => {
          const st = status?.(i);
          return (
            <div key={i} className={`flex items-center gap-1 rounded-lg border p-1 ${selected === i ? "border-blue-500 ring-1 ring-blue-500" : "border-slate-200"}`}>
              <button className="px-1 text-[11px] text-slate-400 hover:text-navy" onClick={() => onSelect?.(i)} aria-label={`show question ${i + 1}`}>
                {st === "done" ? "✓" : st === "pending" ? "…" : st === "error" ? "!" : i + 1}
              </button>
              <input
                className="min-w-0 flex-1 bg-transparent text-sm outline-none"
                value={q}
                aria-label={`question ${i + 1}`}
                onChange={(e) => setQs(qs.map((x, j) => (j === i ? e.target.value : x)))}
                onFocus={() => onSelect?.(i)}
              />
              <button className="px-1 text-slate-400 hover:text-red-600" aria-label={`remove question ${i + 1}`} onClick={() => setQs(qs.filter((_, j) => j !== i))}>×</button>
            </div>
          );
        })}
      </div>
      <div className="mt-3 flex gap-2">
        <button className="btn-ghost" onClick={() => setQs([...qs, ""])}>+ Question</button>
        <button className="btn-primary" disabled={running || !valid.length} onClick={() => onRun(valid)}>
          {running ? "Running…" : "▶ Run batch"}
        </button>
      </div>
    </div>
  );
}
