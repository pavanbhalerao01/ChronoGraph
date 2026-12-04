import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { Health, SourceOut } from "../api/types";

interface AppState {
  health: Health | null;
  sources: SourceOut[];
  apiError: string | null;
  refresh: () => Promise<void>;
  /** Apply trust changes from an F2/F3 trace event immediately (before the next refresh). */
  applyTrust: (changes: Record<string, [number, number]>) => void;
}

const Ctx = createContext<AppState | null>(null);

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<Health | null>(null);
  const [sources, setSources] = useState<SourceOut[]>([]);
  const [apiError, setApiError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [h, s] = await Promise.all([api.health(), api.sources()]);
      setHealth(h);
      setSources(s);
      setApiError(null);
    } catch (e) {
      setApiError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const applyTrust = useCallback((changes: Record<string, [number, number]>) => {
    setSources((prev) => prev.map((s) => (changes[s.id] ? { ...s, reliability: changes[s.id][1] } : s)));
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return <Ctx.Provider value={{ health, sources, apiError, refresh, applyTrust }}>{children}</Ctx.Provider>;
}

export function useAppState(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAppState outside provider");
  return v;
}
