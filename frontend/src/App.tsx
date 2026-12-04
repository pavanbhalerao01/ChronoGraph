import { useState } from "react";

const TABS = ["Live Trace", "Timeline", "Compare", "Results", "Sources"] as const;
type Tab = (typeof TABS)[number];

export default function App() {
  const [tab, setTab] = useState<Tab>("Live Trace");
  return (
    <div className="min-h-screen font-sans text-slate-800">
      <header className="bg-navy text-white px-6 py-3 flex items-center justify-between">
        <div className="text-lg font-bold">ChronoGraph</div>
        <div className="text-sm opacity-80">workspace</div>
      </header>
      <nav className="bg-white border-b border-slate-200 px-6 py-2 flex gap-2" role="tablist">
        {TABS.map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={`px-4 py-1.5 rounded-lg text-sm ${tab === t ? "bg-navy-light text-navy font-semibold" : "text-slate-600 hover:bg-slate-100"}`}
          >
            {t}
          </button>
        ))}
      </nav>
      <main className="p-6" />
    </div>
  );
}
