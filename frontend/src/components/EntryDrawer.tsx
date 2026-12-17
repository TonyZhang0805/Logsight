import { useEffect, useState } from "react";
import { api, type Entry } from "../api";

type Props = {
  entryId: string | null;
  quote: string;
  onClose: () => void;
};

function highlight(content: string, quote: string) {
  if (!quote) return content;
  const index = content.indexOf(quote);
  if (index < 0) return content;
  return (
    <>
      {content.slice(0, index)}
      <mark>{quote}</mark>
      {content.slice(index + quote.length)}
    </>
  );
}

export default function EntryDrawer({ entryId, quote, onClose }: Props) {
  const [entry, setEntry] = useState<Entry | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!entryId) {
      setEntry(null);
      return;
    }
    setError("");
    api
      .getEntry(entryId)
      .then(setEntry)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "这篇日记已删除"));
  }, [entryId]);

  if (!entryId) return null;

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="entry-drawer" onClick={(event) => event.stopPropagation()}>
        <div className="drawer-head">
          <div>
            <p className="eyebrow">日记原文</p>
            <h2>{entry?.entry_date ?? "加载中…"}</h2>
          </div>
          <button className="text-button" onClick={onClose}>
            关闭
          </button>
        </div>
        {error ? (
          <p className="error">{error}</p>
        ) : entry ? (
          <>
            <p className="entry-full">{highlight(entry.content, quote)}</p>
            <a className="text-button" href={`#/entries/${entry.id}`}>
              在日记中打开
            </a>
          </>
        ) : (
          <p className="muted">加载中…</p>
        )}
      </aside>
    </div>
  );
}
