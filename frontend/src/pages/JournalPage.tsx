import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ApiError, api, type Entry } from "../api";
import DateConflictDialog from "../components/DateConflictDialog";
import DraftStatus from "../components/DraftStatus";
import { useDateGuard } from "../hooks/useDateGuard";
import { clearEntryDraftCache } from "../hooks/useEntryDraft";
import { todayLocal } from "../lib/date";
import { MAX_DRAFT_CHARS, useDraft } from "../state/DraftContext";

const PAGE_SIZE = 10;

export default function JournalPage() {
  const location = useLocation();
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
  const [entries, setEntries] = useState<Entry[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const handledFlashKeyRef = useRef<string | null>(null);
  const loadSeqRef = useRef(0);

  useEffect(() => {
    if (handledFlashKeyRef.current === location.key) return;
    handledFlashKeyRef.current = location.key;
    let show = false;
    try {
      if (window.sessionStorage.getItem("logsight.flash") === "saved") {
        window.sessionStorage.removeItem("logsight.flash");
        show = true;
      }
    } catch {
      // ignore storage failures
    }
    setSaved(show);
  }, [location.key]);

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    try {
      const data = await api.listEntriesPage(q, page, PAGE_SIZE);
      if (seq !== loadSeqRef.current) return;
      const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
      if (data.total > 0 && page > pages) {
        setPage(pages);
        return;
      }
      setEntries(data.items);
      setTotal(data.total);
      setPageInput(String(page));
      setError("");
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : "加载失败");
    }
  }, [page, q]);

  useEffect(() => {
    void load();
    return () => {
      loadSeqRef.current += 1;
    };
  }, [load, location.key]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  function jumpToPage() {
    const parsed = Number.parseInt(pageInput, 10);
    if (Number.isNaN(parsed)) {
      setPageInput(String(page));
      return;
    }
    const target = Math.min(Math.max(1, parsed), totalPages);
    setPage(target);
    setPageInput(String(target));
  }

  function changePage(target: number) {
    const next = Math.min(Math.max(1, target), totalPages);
    setPage(next);
    setPageInput(String(next));
  }

  async function createEntry() {
    if (!content.trim()) return;
    setBusy(true);
    setError("");
    try {
      await settleAutosave();
      await api.createEntry(entryDate, content.trim());
      clearDraft();
      clearDateError();
      setSaved(true);
      await load();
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

  async function deleteEntry(entry: Entry) {
    if (!window.confirm(`删除 ${entry.entry_date} 的日记？`)) return;
    try {
      await api.deleteEntry(entry.id);
      clearEntryDraftCache(entry.id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    }
  }

  return (
    <div className="page">
      <section className="hero">
        <div>
          <p className="eyebrow">私人档案 · private archive</p>
          <h1>把这段时间写下来。</h1>
          <p className="lede">日记是原料。想回忆时，去和读过全部日记的 AI 聊聊。</p>
        </div>
        <div className="review-cta">
          <div className="button-row hero-actions">
            <Link className="primary-button" to="/recall">
              去回忆
            </Link>
            <Link className="secondary-button" to="/write">
              专注写日记
            </Link>
          </div>
          <p className="muted">日记更新后，最近卡会自己更新。</p>
        </div>
      </section>

      {(error || dateError) && <p className="error">{error || dateError}</p>}
      {saved && (
        <p className="save-toast" aria-live="polite">
          已保存；最近卡会更新。<Link to="/recall">去聊聊 →</Link>
        </p>
      )}

      <section className="card compose">
        <div className="compose-row">
          <label>
            日期
            <input
              type="date"
              value={entryDate}
              max={todayLocal()}
              disabled={busy || checking}
              onChange={(event) => {
                setSaved(false);
                setError("");
                void requestDateChange(event.target.value);
              }}
            />
          </label>
          <div className="compose-tools">
            <span className="muted">一天一篇 · 100–200 字就够</span>
            <Link className="text-button focus-link" to="/write">
              进入专注写作 →
            </Link>
          </div>
        </div>
        <textarea
          value={content}
          maxLength={MAX_DRAFT_CHARS}
          readOnly={busy}
          aria-busy={busy}
          onChange={(event) => {
            setSaved(false);
            setError("");
            clearDateError();
            setContent(event.target.value);
          }}
          placeholder="今天发生了什么？当时怎么想的？"
          aria-label="日记正文"
          rows={5}
        />
        <div className="compose-meta">
          <DraftStatus status={status} savedAt={savedAt} empty={!content.trim()} />
          <span className="muted">{content.replace(/\s/g, "").length} 字</span>
        </div>
        <div className="compose-actions">
          <button
            className="primary-button"
            onClick={createEntry}
            disabled={busy || checking || !content.trim() || Boolean(conflict)}
          >
            保存日记
          </button>
        </div>
      </section>

      <section className="list-head">
        <h2>日记</h2>
        <input
          className="search"
          value={q}
          onChange={(event) => {
            setQ(event.target.value);
            setPage(1);
          }}
          placeholder="搜索正文…"
        />
      </section>

      {entries.length === 0 ? (
        <p className="empty">
          {q ? "没有匹配的日记。" : "还没有日记。写下第一篇，或先运行语料导入。"}
        </p>
      ) : (
        <div className="entry-list">
          {entries.map((entry) => (
            <article className="entry" key={entry.id}>
              <div className="entry-date">
                <Link to={`/entries/${entry.id}`}>{entry.entry_date}</Link>
              </div>
              <p className="entry-preview">{entry.content}</p>
              <div className="entry-actions">
                <Link className="text-button" to={`/entries/${entry.id}`}>
                  查看
                </Link>
                <Link className="text-button" to={`/write/${entry.id}`}>
                  编辑
                </Link>
                <button className="text-button danger" onClick={() => deleteEntry(entry)}>
                  删除
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      {total > 0 && (
        <nav className="pagination" aria-label="日记分页">
          <button
            className="secondary-button"
            onClick={() => changePage(1)}
            disabled={page <= 1}
          >
            首页
          </button>
          <button
            className="secondary-button"
            onClick={() => changePage(page - 1)}
            disabled={page <= 1}
          >
            上一页
          </button>
          <span className="pagination-status">
            第 {page} / {totalPages} 页 · 共 {total} 篇
          </span>
          <button
            className="secondary-button"
            onClick={() => changePage(page + 1)}
            disabled={page >= totalPages}
          >
            下一页
          </button>
          <button
            className="secondary-button"
            onClick={() => changePage(totalPages)}
            disabled={page >= totalPages}
          >
            末页
          </button>
          <label className="page-jump">
            跳到
            <input
              type="number"
              min={1}
              max={totalPages}
              value={pageInput}
              onChange={(event) => setPageInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") jumpToPage();
              }}
              aria-label="输入页码"
            />
            页
            <button className="secondary-button" onClick={jumpToPage}>
              跳转
            </button>
          </label>
        </nav>
      )}
      {conflict && (
        <DateConflictDialog conflict={conflict} onExit={dismissConflict} />
      )}
    </div>
  );
}
