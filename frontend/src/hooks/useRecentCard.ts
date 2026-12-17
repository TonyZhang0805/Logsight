import { useCallback, useEffect, useRef, useState } from "react";
import { api, type RecentCard } from "../api";

export function useRecentCard() {
  const [card, setCard] = useState<RecentCard | null>(null);
  const [status, setStatus] = useState<"ready" | "generating" | "failed">("ready");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pollTick, setPollTick] = useState(0);
  const requestSeqRef = useRef(0);

  const refresh = useCallback(async () => {
    const seq = ++requestSeqRef.current;
    try {
      const data = await api.getRecentCard();
      if (seq !== requestSeqRef.current) return;
      setCard(data.card);
      setStatus(data.status);
      setError("");
    } catch (err) {
      if (seq !== requestSeqRef.current) return;
      setStatus("failed");
      setError(err instanceof Error ? err.message : "最近卡加载失败");
    } finally {
      if (seq === requestSeqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const onFocus = () => {
      setPollTick((value) => value + 1);
      void refresh();
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [refresh]);

  useEffect(() => {
    if (status !== "generating") return;
    const startedAt = Date.now();
    const timer = window.setInterval(() => {
      if (Date.now() - startedAt >= 10000) {
        window.clearInterval(timer);
        return;
      }
      void refresh();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [pollTick, refresh, status]);

  return { card, status, loading, error, refresh };
}
