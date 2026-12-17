import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import MessageList from "./MessageList";
import type { ChatMessage } from "../api";

function assistantWithEvidence(): ChatMessage {
  return {
    id: "m1",
    role: "assistant",
    content: "六月你写怕选错，九月你写先做着看。",
    status: "complete",
    answer_type: "recall",
    evidence: [
      {
        entry_id: "e1",
        entry_date: "2026-06-12",
        quote: "怕自己选错",
        entry_exists: true,
        entry_changed: true,
      },
    ],
    used_ranges: [
      { start: "2026-09-01", end: "2026-11-30", label: "近三个月", role: "primary" },
    ],
    web_sources: [],
    web_searches: [],
    created_at: "2026-12-06T00:00:00Z",
  };
}

afterEach(cleanup);

function renderMessage(message: ChatMessage) {
  return render(
    <MessageList
      messages={[message]}
      streaming={false}
      streamingText=""
      statusText=""
      drafting={false}
      draftNotice=""
      error=""
      onEvidence={vi.fn()}
    />,
  );
}

describe("MessageList", () => {
  it("renders evidence chips and edited badge", () => {
    render(
      <MessageList
        messages={[assistantWithEvidence()]}
        streaming={false}
        streamingText=""
        statusText=""
        drafting={false}
        draftNotice=""
        error=""
        onEvidence={vi.fn()}
      />,
    );
    expect(screen.getByText("相关日记")).toBeInTheDocument();
    expect(screen.getByText(/后来被修改过/)).toBeInTheDocument();
    expect(screen.getByText("近三个月")).toBeInTheDocument();
  });

  it("keeps the full evidence quote in the chip so CSS can clamp it to two lines", () => {
    const message = assistantWithEvidence();
    const longQuote =
      "社区花园今天开了第一次志愿者例会。我负责整理工具间，把洒水壶和园艺剪按大小排好，回家时手上全是泥土味。";
    message.evidence[0].quote = longQuote;

    render(
      <MessageList
        messages={[message]}
        streaming={false}
        streamingText=""
        statusText=""
        drafting={false}
        draftNotice=""
        error=""
        onEvidence={vi.fn()}
      />,
    );

    const quote = screen.getByText(longQuote);
    expect(quote).toHaveClass("evidence-quote");
    expect(screen.getByTitle(longQuote)).toBeInTheDocument();
  });

  it("shows that a fresh answer did not use the web", () => {
    renderMessage(assistantWithEvidence());
    expect(screen.getByText("本次未联网")).toBeInTheDocument();
  });

  it("shows the actual query and result count when the web was searched", () => {
    renderMessage({
      ...assistantWithEvidence(),
      web_searches: [
        { query: "AI 产品经理 岗位要求", status: "ok", result_count: 1 },
      ],
    });
    expect(
      screen.getByText("已联网搜索「AI 产品经理 岗位要求」 · 1 条资料"),
    ).toBeInTheDocument();
  });

  it("shows failed and empty search outcomes instead of hiding them", () => {
    const failed = renderMessage({
      ...assistantWithEvidence(),
      web_searches: [{ query: "AI 产品经理 岗位要求", status: "failed", result_count: 0 }],
    });
    expect(screen.getByText("联网搜索失败，这次只依据日记回答")).toBeInTheDocument();
    failed.unmount();

    renderMessage({
      ...assistantWithEvidence(),
      web_searches: [{ query: "AI 产品经理 岗位要求", status: "no_results", result_count: 0 }],
    });
    expect(
      screen.getByText("联网搜索「AI 产品经理 岗位要求」没有找到可用资料"),
    ).toBeInTheDocument();
  });

  it("does not print a query blocked by the privacy guard", () => {
    renderMessage({
      ...assistantWithEvidence(),
      web_searches: [
        { query: "社区花园今天开了第一次志愿者例会", status: "blocked", result_count: 0 },
      ],
    });
    expect(screen.getByText(/隐私检查/)).toBeInTheDocument();
    expect(screen.queryByText(/社区花园今天开了第一次志愿者例会/)).not.toBeInTheDocument();
  });

  it("does not call legacy messages without a trace 'not searched'", () => {
    const legacy = renderMessage({ ...assistantWithEvidence(), web_searches: null });
    expect(screen.queryByText("本次未联网")).not.toBeInTheDocument();
    legacy.unmount();

    renderMessage({
      ...assistantWithEvidence(),
      web_searches: null,
      web_sources: [
        {
          title: "公开资料",
          url: "https://example.com/doc",
          snippet: "摘要",
          domain: "example.com",
        },
      ],
    });
    expect(screen.getByText("网上资料")).toBeInTheDocument();
    expect(screen.queryByText("本次未联网")).not.toBeInTheDocument();
  });

  it("renders streaming status when no text yet", () => {
    render(
      <MessageList
        messages={[]}
        streaming
        streamingText=""
        statusText="我在翻 9 月到 11 月的日记…"
        drafting={false}
        draftNotice=""
        error=""
        onEvidence={vi.fn()}
      />,
    );
    expect(screen.getByText(/我在翻/)).toBeInTheDocument();
  });
});

describe("draft states", () => {
  it("labels unverified draft text and shows a retract notice", () => {
    const { rerender } = render(
      <MessageList
        messages={[]}
        streaming
        streamingText="这是一句草稿"
        statusText=""
        drafting
        draftNotice=""
        error=""
        onEvidence={vi.fn()}
      />,
    );
    expect(screen.getByText("草稿 · 核对中")).toBeInTheDocument();
    expect(screen.getByText("这是一句草稿")).toBeInTheDocument();

    rerender(
      <MessageList
        messages={[]}
        streaming
        streamingText=""
        statusText="我在重新核对…"
        drafting={false}
        draftNotice="刚才那句没通过核对，我收回重说。"
        error=""
        onEvidence={vi.fn()}
      />,
    );
    expect(screen.queryByText("草稿 · 核对中")).not.toBeInTheDocument();
    expect(screen.getByText("刚才那句没通过核对，我收回重说。")).toBeInTheDocument();
    expect(screen.getByText("我在重新核对…")).toBeInTheDocument();
  });
});
