import { useEffect, useRef, useState } from "react";
import { streamUrl } from "../api/client";
import type { TraceEvent } from "../api/types";

export type StreamStatus = "idle" | "connecting" | "streaming" | "reconnecting" | "done" | "error";

/**
 * Subscribe to a batch's SSE trace. Reconnects with exponential backoff and resumes after the
 * last seen `seq` (server-side `?after=`), de-duplicating events by seq.
 */
export function useTraceStream(batchId: string | null, onEvent?: (e: TraceEvent) => void) {
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [status, setStatus] = useState<StreamStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const cb = useRef(onEvent);
  cb.current = onEvent;

  useEffect(() => {
    setEvents([]);
    setError(null);
    if (!batchId) {
      setStatus("idle");
      return;
    }
    let es: EventSource | null = null;
    let lastSeq = 0;
    let retry = 0;
    let finished = false;
    let timer: number | undefined;

    const connect = () => {
      setStatus(retry === 0 ? "connecting" : "reconnecting");
      es = new EventSource(`${streamUrl(batchId)}${lastSeq ? `?after=${lastSeq}` : ""}`);
      es.addEventListener("open", () => {
        retry = 0;
        setStatus("streaming");
      });
      es.addEventListener("trace", (m) => {
        const evt = JSON.parse((m as MessageEvent).data) as TraceEvent;
        if (evt.seq <= lastSeq) return;
        lastSeq = evt.seq;
        setEvents((prev) => [...prev, evt]);
        cb.current?.(evt);
      });
      es.addEventListener("done", (m) => {
        finished = true;
        const d = JSON.parse((m as MessageEvent).data) as { status: string; error: string | null };
        setStatus(d.status === "error" ? "error" : "done");
        if (d.error) setError(d.error);
        es?.close();
      });
      es.onerror = () => {
        es?.close();
        if (finished) return;
        retry += 1;
        if (retry > 6) {
          setStatus("error");
          setError("lost connection to the trace stream");
          return;
        }
        setStatus("reconnecting");
        timer = window.setTimeout(connect, Math.min(8000, 250 * 2 ** retry));
      };
    };
    connect();
    return () => {
      finished = true;
      if (timer) window.clearTimeout(timer);
      es?.close();
    };
  }, [batchId]);

  return { events, status, error };
}
