import { useEffect, useRef, useState } from "react";
import { api, type Entry } from "../api";
import { MAX_DRAFT_CHARS, type DraftSaveStatus } from "../state/DraftContext";

const SAVE_DELAY_MS = 600;

type EntryDraftCache = {
  content: string;
  dirty: boolean;
  savedAt: string | null;
};

const ENTRY_DRAFT_PREFIX = "logsight.entry-draft.v1.";

function cacheKey(entryId: string): string {
  return `${ENTRY_DRAFT_PREFIX}${entryId}`;
}

function readCache(entryId: string): EntryDraftCache | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(cacheKey(entryId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<EntryDraftCache>;
    if (typeof parsed.content !== "string") return null;
    return {
      content: parsed.content,
      dirty: Boolean(parsed.dirty),
      savedAt: typeof parsed.savedAt === "string" ? parsed.savedAt : null,
    };
  } catch {
    return null;
  }
}

function writeCache(entryId: string, value: EntryDraftCache): void {
  try {
    window.localStorage.setItem(cacheKey(entryId), JSON.stringify(value));
  } catch {
    // The server copy still protects the edit once it is saved.
  }
}

function removeCache(entryId: string): void {
  try {
    window.localStorage.removeItem(cacheKey(entryId));
  } catch {
    // ignore
  }
}

export function clearEntryDraftCache(entryId: string): void {
  removeCache(entryId);
}

export function clearAllEntryDraftCaches(): void {
  try {
    const keys: string[] = [];
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const key = window.localStorage.key(index);
      if (key?.startsWith(ENTRY_DRAFT_PREFIX)) keys.push(key);
    }
    for (const key of keys) window.localStorage.removeItem(key);
  } catch {
    // ignore storage failures
  }
}

export function useEntryDraft(entryId: string) {
  const [entry, setEntry] = useState<Entry | null>(null);
  const [content, setContentState] = useState("");
  const [status, setStatus] = useState<DraftSaveStatus>("loading");
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");

  const entryRef = useRef<Entry | null>(null);
  const contentRef = useRef("");
  const savedAtRef = useRef<string | null>(null);
  const dirtyRef = useRef(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inflightRef = useRef(false);
  const rerunRef = useRef(false);

  async function flushDraft(): Promise<void> {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (inflightRef.current) {
      rerunRef.current = true;
      return;
    }
    if (!dirtyRef.current) return;
    const current = entryRef.current;
    if (!current) return;
    const snapshot = contentRef.current;

    inflightRef.current = true;
    setStatus("saving");
    setSaveError("");
    try {
      const saved = await api.saveEntryDraft(current.id, snapshot, current.content_hash);
      if (contentRef.current !== snapshot) return;
      dirtyRef.current = false;
      if (saved) {
        savedAtRef.current = saved.updated_at;
        setSavedAt(saved.updated_at);
        writeCache(current.id, {
          content: snapshot,
          dirty: false,
          savedAt: saved.updated_at,
        });
      } else {
        savedAtRef.current = null;
        setSavedAt(null);
        removeCache(current.id);
      }
      setStatus("saved");
    } catch (err) {
      if (contentRef.current === snapshot) {
        setStatus("error");
        setSaveError(err instanceof Error ? err.message : "修改保存失败");
      }
    } finally {
      inflightRef.current = false;
      if (rerunRef.current) {
        rerunRef.current = false;
        if (dirtyRef.current) void flushRef.current();
      }
    }
  }

  const flushRef = useRef(flushDraft);
  flushRef.current = flushDraft;

  function scheduleSave(): void {
    if (timerRef.current !== null) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      void flushRef.current();
    }, SAVE_DELAY_MS);
  }

  function setContent(value: string): void {
    const clipped = value.slice(0, MAX_DRAFT_CHARS);
    setSaveError("");
    setContentState(clipped);
    contentRef.current = clipped;
    dirtyRef.current = true;
    writeCache(entryId, {
      content: clipped,
      dirty: true,
      savedAt: savedAtRef.current,
    });
    setStatus("dirty");
    scheduleSave();
  }

  function clearLocal(): void {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    dirtyRef.current = false;
    rerunRef.current = false;
    removeCache(entryId);
    contentRef.current = "";
    savedAtRef.current = null;
    setContentState("");
    setSavedAt(null);
    setStatus("saved");
  }

  useEffect(() => {
    let cancelled = false;
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    entryRef.current = null;
    contentRef.current = "";
    dirtyRef.current = false;
    savedAtRef.current = null;
    setEntry(null);
    setContentState("");
    setSavedAt(null);
    setLoadError("");
    setSaveError("");
    setStatus("loading");

    async function load(): Promise<void> {
      try {
        const loadedEntry = await api.getEntry(entryId);
        if (cancelled) return;
        entryRef.current = loadedEntry;

        const cache = readCache(entryId);
        if (cache?.dirty) {
          contentRef.current = cache.content;
          dirtyRef.current = true;
          savedAtRef.current = cache.savedAt;
          setEntry(loadedEntry);
          setContentState(cache.content);
          setSavedAt(cache.savedAt);
          setStatus("dirty");
          scheduleSave();
          return;
        }

        const remote = await api.getEntryDraft(entryId);
        if (cancelled) return;
        const nextContent = remote ? remote.content : loadedEntry.content;
        const nextSavedAt = remote?.updated_at ?? null;
        contentRef.current = nextContent;
        savedAtRef.current = nextSavedAt;
        dirtyRef.current = false;
        if (remote) {
          writeCache(entryId, {
            content: nextContent,
            dirty: false,
            savedAt: nextSavedAt,
          });
        } else {
          removeCache(entryId);
        }
        setEntry(loadedEntry);
        setContentState(nextContent);
        setSavedAt(nextSavedAt);
        setStatus("saved");
      } catch (err) {
        if (cancelled) return;
        setLoadError(err instanceof Error ? err.message : "加载失败");
        setStatus("error");
      }
    }

    void load();
    return () => {
      cancelled = true;
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      if (dirtyRef.current) void flushRef.current();
    };
    // entryId is the identity of this editor.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entryId]);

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
    };
  }, []);

  return {
    entry,
    content,
    setContent,
    status,
    savedAt,
    loadError,
    saveError,
    clearLocal,
  };
}
