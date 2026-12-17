import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import WritingDesk from "../components/WritingDesk";
import { useEntryDraft } from "../hooks/useEntryDraft";

export default function EditEntryPage() {
  const { entryId = "" } = useParams<{ entryId: string }>();
  const navigate = useNavigate();
  const {
    entry,
    content,
    setContent,
    status,
    savedAt,
    loadError,
    saveError,
    clearLocal,
  } = useEntryDraft(entryId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (entry) textareaRef.current?.focus();
  }, [entry]);

  const trimmed = content.trim();
  const changed = Boolean(entry) && trimmed.length > 0 && trimmed !== entry!.content;

  async function saveEntry(): Promise<void> {
    if (!entry || !changed || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.updateEntry(entry.id, trimmed);
      clearLocal();
      try {
        window.sessionStorage.setItem("logsight.flash", "entry-saved");
      } catch {
        // ignore storage failures; the entry is already saved
      }
      navigate(`/entries/${entry.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLTextAreaElement>): void {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      void saveEntry();
    }
  }

  if (!entry) {
    return (
      <div className="write-page">
        <header className="write-header">
          <Link className="write-brand" to="/">
            Logsight
          </Link>
          <div className="write-header-actions">
            <Link className="quiet-link" to="/">
              ← 回到日记
            </Link>
          </div>
        </header>
        {loadError ? (
          <p className="error">{loadError}</p>
        ) : (
          <p className="muted">正在打开这篇日记…</p>
        )}
      </div>
    );
  }

  return (
    <WritingDesk
      mode="edit"
      eyebrow="编辑日记 · edit"
      title="这一天，慢慢改。"
      lede="没点保存之前，日记原文不会变；修改会自动留在这里，切到别的页面或重启应用都还在。"
      dateControl={
        <div className="write-date write-date-fixed">
          <span>日期</span>
          <strong>{entry.entry_date}</strong>
        </div>
      }
      content={content}
      onContentChange={(value) => {
        setError("");
        setContent(value);
      }}
      status={status}
      savedAt={savedAt}
      idle={trimmed === entry.content}
      error={error || saveError}
      busy={busy}
      canSave={changed}
      onSave={() => void saveEntry()}
      saveLabel="保存修改"
      backTo={`/entries/${entry.id}`}
      backLabel="← 查看日记"
      footnote="只有点「保存修改」才会更新日记；不保存，看到的仍然是原文。"
      textareaRef={textareaRef}
      onTextareaKeyDown={handleKeyDown}
    />
  );
}
