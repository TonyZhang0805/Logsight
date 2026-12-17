import type { RecentCard } from "../api";

type Props = {
  card: RecentCard;
  variant: "preview" | "conversation";
  expanded?: boolean;
  updated?: boolean;
  onStart?: () => void;
  onSuggestion?: (text: string) => void;
  onToggle?: () => void;
};

function dayLabel(value: string): string {
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日`;
}

export default function RecentCardView({
  card,
  variant,
  expanded = true,
  updated = false,
  onStart,
  onSuggestion,
  onToggle,
}: Props) {
  const preview = variant === "preview";
  return (
    <section className={`recent-card ${preview ? "recent-card-preview" : "recent-card-conversation"}`}>
      <div className="recent-card-head">
        <span className="eyebrow">最近 · recent</span>
        <span className="muted">{`基于 ${dayLabel(card.range.end)}的日记`}</span>
      </div>
      {updated && <p className="recent-card-updated">最近卡已更新</p>}
      <p className="recent-card-observation">{card.observation}</p>
      {preview ? (
        <div className="recent-card-actions">
          <button className="primary-button" onClick={onStart}>
            开始聊
          </button>
        </div>
      ) : (
        <>
          <button className="text-button" onClick={onToggle}>
            {expanded ? "收起" : "展开最近卡"}
          </button>
          {expanded && card.suggestions.length > 0 && (
            <div className="suggestion-list">
              {card.suggestions.map((suggestion) => (
                <button
                  key={suggestion}
                  className="suggestion-chip"
                  onClick={() => onSuggestion?.(suggestion)}
                >
                  {suggestion}
                </button>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
