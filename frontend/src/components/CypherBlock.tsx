export default function CypherBlock({ cypher }: { cypher: string }) {
  return (
    <details className="mt-2 group">
      <summary className="cursor-pointer text-[11px] font-semibold text-slate-500 hover:text-navy select-none">Cypher</summary>
      <pre className="mt-1 whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-2 font-mono text-[11px] text-slate-700">{cypher}</pre>
    </details>
  );
}
