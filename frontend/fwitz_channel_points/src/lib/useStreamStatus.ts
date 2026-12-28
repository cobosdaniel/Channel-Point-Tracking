import { useEffect, useState } from "react";

const API_BASE = import.meta.env.VITE_API_URL;
const POLL_MS = 30_000;
const TIMEOUT_MS = 10_000;

type StreamStatus = {
  live: boolean | null;
  started_at?: string;
  session_id?: number;
  required_day?: boolean;
  scheduled_day?: string | null;
};

type Snapshot = { login: string; status: StreamStatus; loaded: boolean; notFound: boolean };

/** Twitch-backed status is independent of streak history and EventSub delivery. */
export function useStreamStatus(login: string | undefined, revision = 0) {
  const [snapshot, setSnapshot] = useState<Snapshot>();

  useEffect(() => {
    if (!login) return;
    let disposed = false;
    let requestId = 0;
    let controller: AbortController | undefined;
    let timeout: ReturnType<typeof setTimeout> | undefined;

    async function refresh() {
      const id = ++requestId;
      controller?.abort();
      clearTimeout(timeout);
      controller = new AbortController();
      timeout = setTimeout(() => controller?.abort(), TIMEOUT_MS);
      let status: StreamStatus = { live: null };
      let notFound = false;
      try {
        const response = await fetch(`${API_BASE}/api/public/${encodeURIComponent(login!)}/status`, {
          signal: controller.signal,
        });
        notFound = response.status === 404;
        if (response.ok) {
          const data = await response.json();
          if (data.live === true || data.live === false) status = data;
        }
      } catch {
        // An unavailable Twitch/API response must not preserve a stale LIVE badge
        // or claim the channel is offline. The next poll/focus retries it.
      } finally {
        if (!disposed && id === requestId) {
          clearTimeout(timeout);
          setSnapshot({ login: login!, status, loaded: true, notFound });
        }
      }
    }

    void refresh();
    const interval = setInterval(() => void refresh(), POLL_MS);
    const onFocus = () => void refresh();
    const onVisibility = () => { if (document.visibilityState === "visible") void refresh(); };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      disposed = true;
      controller?.abort();
      clearTimeout(timeout);
      clearInterval(interval);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [login, revision]);

  const current = snapshot?.login === login ? snapshot : undefined;
  return {
    status: current?.status ?? { live: null },
    loading: !current?.loaded,
    notFound: current?.notFound ?? false,
  };
}
