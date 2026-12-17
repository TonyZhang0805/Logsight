import type { KeyboardEvent as ReactKeyboardEvent, ReactNode, RefObject } from "react";
import { Link } from "react-router-dom";
import DraftStatus from "./DraftStatus";
import { MAX_DRAFT_CHARS, type DraftSaveStatus } from "../state/DraftContext";

type Props = {
  mode: "new" | "edit";
  eyebrow: string;
  title: string;
  lede: string;
  dateControl: ReactNode;
  content: string;
  onContentChange: (value: string) => void;
  status: DraftSaveStatus;
  savedAt: string | null;
  idle: boolean;
  error?: string;
  busy?: boolean;
  canSave: boolean;
  onSave: () => void;
  saveLabel: string;
  backTo: string;
  backLabel: string;
  footnote: string;
  textareaRef?: RefObject<HTMLTextAreaElement | null>;
  onTextareaKeyDown?: (event: ReactKeyboardEvent<HTMLTextAreaElement>) => void;
};

export default function WritingDesk({
  mode,
  eyebrow,
  title,
  lede,
  dateControl,
  content,
  onContentChange,
  status,
  savedAt,
  idle,
  error,
  busy = false,
  canSave,
  onSave,
  saveLabel,
  backTo,
  backLabel,
  footnote,
  textareaRef,
  onTextareaKeyDown,
}: Props) {
  const chars = content.replace(/\s/g, "").length;

  return (
    <div className="write-page">
      <header className="write-header">
        <Link className="write-brand" to="/">
          Logsight
        </Link>
        <div className="write-header-actions">
          <DraftStatus
            status={status}
            savedAt={savedAt}
            empty={idle}
            mode={mode}
          />
          <Link className="quiet-link" to={backTo}>
            {backLabel}
          </Link>
        </div>
      </header>

      <section className="write-intro">
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="lede">{lede}</p>
      </section>

      {error && <p className="error">{error}</p>}

      <section className="write-paper">
        <div className="write-paper-head">
          {dateControl}
          <span className="write-count">{chars} 字 · 建议 100–200 字</span>
        </div>
        <textarea
          ref={textareaRef}
          className="write-textarea"
          value={content}
          maxLength={MAX_DRAFT_CHARS}
          readOnly={busy}
          aria-busy={busy}
          onChange={(event) => onContentChange(event.target.value)}
          onKeyDown={onTextareaKeyDown}
          placeholder="今天发生了什么？当时怎么想的？"
          aria-label="日记正文"
          rows={6}
          spellCheck={false}
        />
        <div className="write-actions">
          <span className="write-hint">⌘ / Ctrl + Enter 保存</span>
          <button
            className="primary-button"
            onClick={onSave}
            disabled={busy || !canSave}
          >
            {saveLabel}
          </button>
        </div>
      </section>

      <p className="write-footnote">{footnote}</p>
    </div>
  );
}
