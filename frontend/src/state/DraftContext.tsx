import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api } from "../api";
import { todayLocal } from "../lib/date";

export type DraftSaveStatus = "loading" | "dirty" | "saving" | "saved" | "error";

export const MAX_DRAFT_CHARS = 5000;

type CachedDraft = {
  entry_date: string;
  content: string;
  dirty: boolean;
  savedAt: string | null;
  updatedAt: string | null;
};

type DraftContextValue = {
  entryDate: string;
  content: string;
  status: DraftSaveStatus;
  savedAt: string | null;
  setEntryDate: (value: string) => void;
  setContent: (value: string) => void;
  clearDraft: () => void;
  settleAutosave: () => Promise<void>;
  resumeAutosave: () => void;
};

const CACHE_KEY = "logsight.draft.v1";
const SAVE_DELAY_MS = 600;

const DraftContext = createContext<DraftContextValue | null>(null);

function emptyCache(): CachedDraft {
  return {
    entry_date: todayLocal(),
    content: "",
    dirty: false,
    savedAt: null,
    updatedAt: null,
  };
}

function readCache(): CachedDraft | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<CachedDraft>;
    if (typeof parsed.entry_date !== "string" || typeof parsed.content !== "string") {
      return null;
    }
    return {
      entry_date: parsed.entry_date,
      content: parsed.content,
      dirty: Boolean(parsed.dirty),
      savedAt: typeof parsed.savedAt === "string" ? parsed.savedAt : null,
      updatedAt: typeof parsed.updatedAt === "string" ? parsed.updatedAt : null,
    };
  } catch {
    return null;
  }
}

function writeCache(value: CachedDraft): void {
  try {
    window.localStorage.setItem(CACHE_KEY, JSON.stringify(value));
  } catch {
    // localStorage may be unavailable; the server copy still protects the draft.
  }
}

function removeCache(): void {
  try {
    window.localStorage.removeItem(CACHE_KEY);
  } catch {
    // ignore
  }
}

export function DraftProvider({ children }: { children: ReactNode }) {
  const initialRef = useRef<CachedDraft | null>(null);
  if (initialRef.current === null) {
    initialRef.current = readCache() ?? emptyCache();
  }
  const initial = initialRef.current;

  const [entryDate, setEntryDateState] = useState(initial.entry_date);
  const [content, setContentState] = useState(initial.content);
  const [status, setStatus] = useState<DraftSaveStatus>(
    initial.dirty ? "dirty" : initial.content ? "saved" : "loading",
  );
  const [savedAt, setSavedAt] = useState<string | null>(initial.savedAt);

  const cacheRef = useRef<CachedDraft>(initial);
  const dirtyRef = useRef(initial.dirty);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inflightRef = useRef(false);
  const rerunRef = useRef(false);
  const defaultDateRequestRef = useRef(0);
  const draftEpochRef = useRef(0);
  const suspendedRef = useRef(false);
  const waitersRef = useRef<Array<() => void>>([]);

  async function refreshDefaultDate(): Promise<void> {
    const request = ++defaultDateRequestRef.current;
    try {
      const { date } = await api.availableEntryDate();
      if (request !== defaultDateRequestRef.current) return;
      if (dirtyRef.current || cacheRef.current.content.trim()) return;
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return;
      cacheRef.current = { ...cacheRef.current, entry_date: date };
      setEntryDateState(date);
    } catch {
      // Keep today's date when the lookup is unavailable.
    }
  }

  async function flushDraft(): Promise<void> {
    if (suspendedRef.current) return;
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (inflightRef.current) {
      rerunRef.current = true;
      return;
    }
    if (!dirtyRef.current) return;

    const snapshot = { ...cacheRef.current };
    if (!snapshot.content.trim()) {
      dirtyRef.current = false;
      cacheRef.current = { ...snapshot, dirty: false };
      removeCache();
      setStatus("saved");
      void api.deleteDraft().catch(() => undefined);
      return;
    }

    const epoch = draftEpochRef.current;
    inflightRef.current = true;
    setStatus("saving");
    try {
      const saved = await api.saveDraft(snapshot.entry_date, snapshot.content);
      if (epoch !== draftEpochRef.current) return;
      const latest = cacheRef.current;
      if (latest.entry_date === snapshot.entry_date && latest.content === snapshot.content) {
        const next: CachedDraft = {
          ...latest,
          dirty: false,
          savedAt: saved.updated_at,
          updatedAt: saved.updated_at,
        };
        dirtyRef.current = false;
        cacheRef.current = next;
        writeCache(next);
        setSavedAt(saved.updated_at);
        setStatus("saved");
      }
    } catch {
      if (epoch !== draftEpochRef.current) return;
      const latest = cacheRef.current;
      if (latest.entry_date === snapshot.entry_date && latest.content === snapshot.content) {
        setStatus("error");
      }
    } finally {
      inflightRef.current = false;
      if (rerunRef.current) {
        rerunRef.current = false;
        if (dirtyRef.current) void flushRef.current();
      }
      const waiters = waitersRef.current;
      if (waiters.length) {
        waitersRef.current = [];
        for (const resolve of waiters) resolve();
      }
    }
  }

  const flushRef = useRef(flushDraft);
  flushRef.current = flushDraft;

  async function settleAutosave(): Promise<void> {
    // Pause new timers, then wait for any write already on the wire. Callers do
    // this before an entry save / delete-all and resume in their finally block.
    suspendedRef.current = true;
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    rerunRef.current = false;
    while (inflightRef.current) {
      await new Promise<void>((resolve) => {
        waitersRef.current.push(resolve);
      });
    }
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    rerunRef.current = false;
  }

  function resumeAutosave(): void {
    suspendedRef.current = false;
    if (dirtyRef.current) scheduleSave();
  }

  function scheduleSave(): void {
    if (suspendedRef.current) return;
    if (timerRef.current !== null) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      void flushRef.current();
    }, SAVE_DELAY_MS);
  }

  function markDirty(patch: Partial<CachedDraft>): void {
    defaultDateRequestRef.current += 1;
    const next: CachedDraft = { ...cacheRef.current, ...patch, dirty: true };
    cacheRef.current = next;
    dirtyRef.current = true;
    writeCache(next);
    setStatus("dirty");
    scheduleSave();
  }

  function setEntryDate(value: string): void {
    if (!value) return;
    setEntryDateState(value);
    markDirty({ entry_date: value });
  }

  function setContent(value: string): void {
    const clipped = value.slice(0, MAX_DRAFT_CHARS);
    setContentState(clipped);
    markDirty({ content: clipped });
  }

  function clearDraft(): void {
    draftEpochRef.current += 1;
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    dirtyRef.current = false;
    rerunRef.current = false;
    const next = emptyCache();
    cacheRef.current = next;
    removeCache();
    setEntryDateState(next.entry_date);
    setContentState("");
    setSavedAt(null);
    setStatus("saved");
    void refreshDefaultDate();
    // The backend clears the draft in the same transaction that creates the
    // entry, so no extra DELETE is needed here (and a late DELETE could race a
    // fresh draft).
  }

  useEffect(() => {
    let cancelled = false;
    const cache = readCache();
    if (cache?.dirty && cache.content.trim()) {
      // Unsaved local edits are newer than the server; push them after mount.
      dirtyRef.current = true;
      setStatus("dirty");
      scheduleSave();
      return () => {
        cancelled = true;
      };
    }

    async function load(): Promise<void> {
      const epoch = draftEpochRef.current;
      try {
        const remote = await api.getDraft();
        if (cancelled || epoch !== draftEpochRef.current) return;
        if (dirtyRef.current) {
          // The reader started typing before the server answered; local wins.
          scheduleSave();
          return;
        }
        if (remote) {
          const next: CachedDraft = {
            entry_date: remote.entry_date,
            content: remote.content,
            dirty: false,
            savedAt: remote.updated_at,
            updatedAt: remote.updated_at,
          };
          cacheRef.current = next;
          writeCache(next);
          setEntryDateState(remote.entry_date);
          setContentState(remote.content);
          setSavedAt(remote.updated_at);
          setStatus("saved");
        } else {
          // The server has no draft. A clean local cache is stale; drop it.
          if (cache?.content) removeCache();
          cacheRef.current = emptyCache();
          setEntryDateState(todayLocal());
          setContentState("");
          setSavedAt(null);
          setStatus("saved");
          void refreshDefaultDate();
        }
      } catch {
        if (cancelled || epoch !== draftEpochRef.current) return;
        setStatus(cacheRef.current.content.trim() ? "error" : "saved");
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
    // The restore path runs once per app boot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    function flushOnHide(): void {
      if (dirtyRef.current) void flushRef.current();
    }
    function flushWhenHidden(): void {
      if (document.visibilityState === "hidden") flushOnHide();
    }
    window.addEventListener("pagehide", flushOnHide);
    document.addEventListener("visibilitychange", flushWhenHidden);
    return () => {
      window.removeEventListener("pagehide", flushOnHide);
      document.removeEventListener("visibilitychange", flushWhenHidden);
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      flushOnHide();
    };
  }, []);

  useEffect(() => {
    function onStorage(event: StorageEvent): void {
      if (event.key !== CACHE_KEY) return;
      if (!event.newValue) {
        if (!dirtyRef.current) {
          const next = emptyCache();
          cacheRef.current = next;
          setEntryDateState(next.entry_date);
          setContentState("");
          setSavedAt(null);
          setStatus("saved");
        }
        return;
      }
      const next = readCache();
      if (!next || dirtyRef.current) return;
      cacheRef.current = next;
      setEntryDateState(next.entry_date);
      setContentState(next.content);
      setSavedAt(next.savedAt);
      setStatus(next.dirty ? "saving" : "saved");
    }
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  return (
    <DraftContext.Provider
      value={{
        entryDate,
        content,
        status,
        savedAt,
        setEntryDate,
        setContent,
        clearDraft,
        settleAutosave,
        resumeAutosave,
      }}
    >
      {children}
    </DraftContext.Provider>
  );
}

export function useDraft(): DraftContextValue {
  const value = useContext(DraftContext);
  if (value === null) {
    throw new Error("useDraft must be used inside DraftProvider");
  }
  return value;
}
