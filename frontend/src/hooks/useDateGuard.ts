import { useRef, useState } from "react";
import { api, type Entry } from "../api";
import { todayLocal } from "../lib/date";
import { useDraft } from "../state/DraftContext";

export type DateConflict = {
  date: string;
  entry: Entry;
};

export function useDateGuard() {
  const { entryDate, setEntryDate } = useDraft();
  const [conflict, setConflict] = useState<DateConflict | null>(null);
  const [checking, setChecking] = useState(false);
  const [dateError, setDateError] = useState("");
  const seqRef = useRef(0);

  async function requestDateChange(date: string): Promise<void> {
    if (!date) return;
    if (date === entryDate) {
      setDateError("");
      return;
    }
    if (date > todayLocal()) {
      setDateError("不能选择未来的日期，只能写今天或更早的日记。");
      return;
    }
    setDateError("");
    const seq = ++seqRef.current;
    setChecking(true);
    try {
      const entry = await api.entryOnDate(date);
      if (seq !== seqRef.current) return;
      if (entry) {
        setConflict({ date, entry });
      } else {
        setConflict(null);
        setEntryDate(date);
      }
    } catch {
      if (seq !== seqRef.current) return;
      // Let the save request surface any real conflict.
      setEntryDate(date);
    } finally {
      if (seq === seqRef.current) setChecking(false);
    }
  }

  async function showConflictForCurrentDate(): Promise<boolean> {
    try {
      const entry = await api.entryOnDate(entryDate);
      if (!entry) return false;
      setConflict({ date: entryDate, entry });
      return true;
    } catch {
      return false;
    }
  }

  function dismissConflict(): void {
    setConflict(null);
  }

  function clearDateError(): void {
    setDateError("");
  }

  return {
    conflict,
    checking,
    dateError,
    requestDateChange,
    showConflictForCurrentDate,
    dismissConflict,
    clearDateError,
  };
}
