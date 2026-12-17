import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api } from "../api";
import DateConflictDialog from "../components/DateConflictDialog";
import WritingDesk from "../components/WritingDesk";
import { useDateGuard } from "../hooks/useDateGuard";
import { useDraft } from "../state/DraftContext";
import { todayLocal } from "../lib/date";

export default function WritePage() {
  const navigate = useNavigate();
  const {
    entryDate,
    content,
    setContent,
    status,
    savedAt,
    clearDraft,
    settleAutosave,
    resumeAutosave,
  } = useDraft();
  const {
    conflict,
    checking,
    dateError,
    requestDateChange,
    showConflictForCurrentDate,
    dismissConflict,
    clearDateError,
  } = useDateGuard();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    textareaRef.current?.focus();
  }, []);

  const dirty = content.trim().length > 0;

  async function saveEntry(): Promise<void> {
    if (!dirty || busy || checking || conflict) return;
    setBusy(true);
    setError("");
    try {
      await settleAutosave();
      await api.createEntry(entryDate, content.trim());
      clearDraft();
      try {
        window.sessionStorage.setItem("logsight.flash", "saved");
      } catch {
        // ignore storage failures; the entry is already saved
      }
      navigate("/");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const shown = await showConflictForCurrentDate();
        if (!shown) setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : "保存失败");
      }
    } finally {
      resumeAutosave();
      setBusy(false);
    }
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLTextAreaElement>): void {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      void saveEntry();
    }
  }

  return (
    <>
      <WritingDesk
        mode="new"
        eyebrow="专注写作 · focus"
        title="今天，慢慢写。"
        lede="不用一次写完。草稿会自动保留，切到别的页面、刷新或重启应用都不会丢。"
        dateControl={
          <label className="write-date">
            日期
            <input
              type="date"
              value={entryDate}
              max={todayLocal()}
              disabled={busy || checking}
              onChange={(event) => {
                setError("");
                void requestDateChange(event.target.value);
              }}
            />
          </label>
        }
        content={content}
        onContentChange={(value) => {
          setError("");
          clearDateError();
          setContent(value);
        }}
        status={status}
        savedAt={savedAt}
        idle={!dirty}
        error={error || dateError}
        busy={busy || checking}
        canSave={dirty && !conflict}
        onSave={() => void saveEntry()}
        saveLabel="保存日记"
        backTo="/"
        backLabel="← 回到日记"
        footnote="草稿在输入时自动保留；只有点「保存日记」才会进入日记列表。"
        textareaRef={textareaRef}
        onTextareaKeyDown={handleKeyDown}
      />
      {conflict && (
        <DateConflictDialog conflict={conflict} onExit={dismissConflict} />
      )}
    </>
  );
}
