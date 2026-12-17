import type { ChatEvidence } from "../api";

type Props = {
  items: ChatEvidence[];
  onOpen: (item: ChatEvidence) => void;
};

export default function EvidenceChips({ items, onOpen }: Props) {
  if (items.length === 0) return null;
  return (
    <div className="evidence-block">
      <p className="evidence-label">相关日记</p>
      <div className="evidence-chips">
        {items.map((item) => (
          <button
            key={`${item.entry_id}-${item.quote}`}
            className={`evidence-chip ${item.entry_changed ? "changed" : ""}`}
            onClick={() => onOpen(item)}
            title={item.quote}
          >
            <span>{item.entry_date}</span>
            <span className="evidence-quote">{item.quote}</span>
            {!item.entry_exists && <span className="evidence-badge">已删除</span>}
            {item.entry_exists && item.entry_changed && (
              <span className="evidence-badge">后来被修改过</span>
            )}
          </button>
        ))}
      </div>
    </div>
  );
}
