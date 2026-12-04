import { useState, type ReactNode } from "react";
import { AppStateProvider, useAppState } from "./hooks/useAppState";
import Compare from "./pages/Compare";
import LiveTrace from "./pages/LiveTrace";
import Results from "./pages/Results";
import Sources from "./pages/Sources";
import Timeline from "./pages/Timeline";

const TABS = ["Live Trace", "Timeline", "Compare", "Results", "Sources"] as const;
type Tab = (typeof TABS)[number];

const PAGES: Record<Tab, () => ReactNode> = {
  "Live Trace": () => <LiveTrace />,
  Timeline: () => <Timeline />,
  Compare: () => <Compare />,
  Results: () => <Results />,
  Sources: () => <Sources />,
};

function TopBar() {
  const { health, apiError } = useAppState();
  const ws = health?.workspace;
  return (
    <header className="flex items-center justify-between bg-navy px-6 py-3 text-white">
      <div className="text-lg font-bold">ChronoGraph <span className="font-normal opacity-70">· live engine</span></div>
      <div className="flex items-center gap-3 text-sm opacity-90" aria-live="polite">
        {apiError ? (
          <span className="rounded bg-red-600 px-2 py-0.5">API unreachable: {apiError}</span>
        ) : ws ? (
          <>
            <span className="rounded bg-white/15 px-2 py-0.5 uppercase tracking-wide text-xs">{ws.mode}</span>
            <span>workspace: {ws.kind === "demo" ? "Acme demo" : ws.kind}</span>
            <span>· {ws.n_sources} sources</span>
            <span>· {ws.n_claims} claims</span>
            <span title={health?.live_problem ?? health?.neo4j}>
              · Neo4j: {(health?.neo4j ?? "").split(":")[0].replace("_", " ")}
              {health?.mode === "live" && <> · LLM: {health?.live_problem ? <span className="text-amber-300">not ready</span> : health?.llm}</>}
            </span>
          </>
        ) : (
          <span>connecting…</span>
        )}
      </div>
    </header>
  );
}

function Shell() {
  const [tab, setTab] = useState<Tab>("Live Trace");
  const [visited, setVisited] = useState<Set<Tab>>(new Set(["Live Trace"]));
  const go = (t: Tab) => {
    setTab(t);
    setVisited((v) => new Set(v).add(t));
  };
  return (
    <div className="min-h-screen font-sans text-slate-800">
      <TopBar />
      <nav className="flex gap-2 border-b border-slate-200 bg-white px-6 py-2" role="tablist" aria-label="Views">
        {TABS.map((t) => (
          <button
            key={t}
            role="tab"
            id={`tab-${t}`}
            aria-selected={tab === t}
            aria-controls={`panel-${t}`}
            onClick={() => go(t)}
            className={`rounded-lg px-4 py-1.5 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${tab === t ? "bg-navy-light font-semibold text-navy" : "text-slate-600 hover:bg-slate-100"}`}
          >
            {t}
          </button>
        ))}
      </nav>
      <main className="p-6">
        {/* Pages stay mounted after the first visit so a running trace keeps its state across tabs. */}
        {TABS.filter((t) => visited.has(t)).map((t) => (
          <section key={t} id={`panel-${t}`} role="tabpanel" aria-labelledby={`tab-${t}`} hidden={tab !== t}>
            {PAGES[t]()}
          </section>
        ))}
      </main>
    </div>
  );
}

export default function App() {
  return (
    <AppStateProvider>
      <Shell />
    </AppStateProvider>
  );
}
