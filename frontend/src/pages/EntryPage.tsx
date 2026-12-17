import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { api, type Entry, type EntryDraft } from "../api";

export default function EntryPage() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const [entry, setEntry] = useState<Entry | null>(null);
  const [draft, setDraft] = useState<EntryDraft | null>(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const handledFlashKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (handledFlashKeyRef.current === location.key) return;
    handledFlashKeyRef.current = location.key;
    let show = false;
    try {
      if (window.sessionStorage.getItem("logsight.flash") === "entry-saved") {
        window.sessionStorage.removeItem("logsight.flash");
        show = true;
      }
    } catch {
      // ignore storage failures
    }
    setSaved(show);
  }, [location.key]);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    setError("");
    setEntry(null);
    setDraft(null);
    api
      .getEntry(id)
      .then((value) => {
        if (!cancelled) setEntry(value);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "加载失败");
      });
    api
      .getEntryDraft(id)
      .then((value) => {
        if (!cancelled) setDraft(value);
      })
      .catch(() => {
        if (!cancelled) setDraft(null);
      });
    return () => {
      cancelled = true;
    };
  }, [id, location.key]);

  return (
    <div className="page narrow">
      <p className="eyebrow">日记原文</p>
      {error && <p className="error">{error}</p>}
      {saved && (
        <p className="save-toast" aria-live="polite">
          已经保存修改。
        </p>
      )}
      {entry && (
        <>
          <h1>{entry.entry_date}</h1>
          {draft && (
            <p className="draft-hint">
              这一天有一份还没保存的修改。
              <Link to={`/write/${entry.id}`}>继续编辑 →</Link>
            </p>
          )}
          <p className="entry-full">{entry.content}</p>
          <div className="button-row entry-view-actions">
            <Link className="secondary-button" to={`/write/${entry.id}`}>
              编辑这篇日记
            </Link>
          </div>
        </>
      )}
      {!entry && !error && <p className="muted">加载中…</p>}
      <p className="back-link">
        <Link to="/">← 回到日记</Link> · <Link to="/recall">回到回忆</Link>
      </p>
    </div>
  );
}
