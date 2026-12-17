import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import RecentCardView from "./RecentCard";
import type { RecentCard } from "../api";

const card: RecentCard = {
  id: "card-1",
  diary_revision: 3,
  observation: "这两周你三次提到项目，语气一次比一次紧。",
  suggestions: ["我最近是不是把自己逼得太紧了？", "要不要从 12 月 3 日聊起？"],
  evidence: [],
  range: { start: "2026-11-23", end: "2026-12-06", label: "最近两周", role: "primary" },
  status: "ready",
  created_at: "2026-12-06T00:00:00Z",
};

describe("RecentCard", () => {
  it("preview shows observation and start button but no suggestions", () => {
    render(<RecentCardView card={card} variant="preview" onStart={vi.fn()} />);
    expect(screen.getByText(card.observation)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "开始聊" })).toBeInTheDocument();
    expect(screen.queryByText(card.suggestions[0])).not.toBeInTheDocument();
    expect(screen.getByText(/基于 12 月 6 日的日记/)).toBeInTheDocument();
  });

  it("conversation shows clickable suggestions", () => {
    render(
      <RecentCardView
        card={card}
        variant="conversation"
        onSuggestion={vi.fn()}
        onToggle={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: card.suggestions[0] })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "收起" })).toBeInTheDocument();
  });
});
