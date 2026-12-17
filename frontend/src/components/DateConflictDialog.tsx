import { useEffect } from "react";
import { Link } from "react-router-dom";
import type { DateConflict } from "../hooks/useDateGuard";

type Props = {
  conflict: DateConflict;
  onExit: () => void;
};

export default function DateConflictDialog({ conflict, onExit }: Props) {
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent): void {
      if (event.key === "Escape") onExit();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onExit]);

  return (
    <div
      className="dialog-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onExit();
      }}
    >
      <div
        className="dialog-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="date-conflict-title"
      >
        <p className="eyebrow">这一天已经写过了</p>
        <h2 id="date-conflict-title">{conflict.date} 已有日记</h2>
        <p className="dialog-copy">
          每个日期只能写一篇日记。你可以进入当天日记的编辑，或者退出后换一天。
        </p>
        <div className="dialog-actions">
          <button type="button" className="secondary-button" onClick={onExit}>
            退出
          </button>
          <Link
            className="primary-button"
            to={`/write/${conflict.entry.id}`}
            onClick={onExit}
          >
            编辑当天日记
          </Link>
        </div>
      </div>
    </div>
  );
}
