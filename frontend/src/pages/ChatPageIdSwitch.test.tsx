import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import ChatPage from "./ChatPage";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function detail(id: string, text: string) {
  return {
    conversation: {
      id,
      title: `会话-${id}`,
      created_at: "2026-12-17T10:00:00+00:00",
      updated_at: "2026-12-17T10:00:00+00:00",
      message_count: 1,
    },
    messages: [
      {
        id: `m-${id}`,
        role: "assistant",
        content: text,
        status: "complete",
        evidence: [],
        used_ranges: [],
        web_sources: [],
        web_searches: null,
        created_at: "2026-12-17T10:00:00+00:00",
      },
    ],
    recent_card: null,
  };
}

let navigateRef: ReturnType<typeof useNavigate> | null = null;
function NavProbe() {
  navigateRef = useNavigate();
  return null;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  navigateRef = null;
});

function sseError(message: string): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(`event: error\ndata: ${JSON.stringify({ message })}\n\n`));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

function baseFetch(details: Record<string, () => Promise<Response> | Response>) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://localhost");
    if (url.pathname === "/api/meta") {
      return jsonResponse({
        mode: "mock",
        model: "mock",
        web_search_enabled: false,
        diary: { first_date: null, last_date: null, count: 0 },
        limits: { max_message_chars: 4000, max_tool_calls: 4 },
      });
    }
    if (url.pathname === "/api/recent-card") {
      return jsonResponse({ card: null, status: "ready", diary_revision: 0 });
    }
    const match = url.pathname.match(/^\/api\/conversations\/([^/]+)$/);
    if (match) {
      const handler = details[match[1]];
      if (handler) return handler();
      return jsonResponse({ detail: "会话不存在" }, 404);
    }
    return jsonResponse(null);
  });
}

function renderChat(initial: string) {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <NavProbe />
      <Routes>
        <Route path="/recall/:id" element={<ChatPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

it("clears an old conversation and its error when the route id changes", async () => {
  vi.stubGlobal(
    "fetch",
    baseFetch({
      c1: () => jsonResponse(detail("c1", "c1 的第一条消息")),
      cbad: () => jsonResponse({ detail: "服务器炸了" }, 500),
      c2: () => jsonResponse(detail("c2", "c2 的第一条消息")),
    }),
  );

  renderChat("/recall/c1");
  await screen.findByText("c1 的第一条消息");

  await act(async () => {
    navigateRef!("/recall/cbad");
  });
  await screen.findByText("服务器炸了");
  expect(screen.queryByText("c1 的第一条消息")).not.toBeInTheDocument();

  await act(async () => {
    navigateRef!("/recall/c2");
  });
  await screen.findByText("c2 的第一条消息");
  expect(screen.queryByText("服务器炸了")).not.toBeInTheDocument();
});

it("does not apply a failed send's follow-up error to a different conversation", async () => {
  let c1DetailCalls = 0;
  let releaseOldLoad: (() => void) | null = null;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/meta") {
        return jsonResponse({
          mode: "mock",
          model: "mock",
          web_search_enabled: false,
          diary: { first_date: null, last_date: null, count: 0 },
          limits: { max_message_chars: 4000, max_tool_calls: 4 },
        });
      }
      if (url.pathname === "/api/recent-card") {
        return jsonResponse({ card: null, status: "ready", diary_revision: 0 });
      }
      if (url.pathname === "/api/conversations/c1/messages" && method === "POST") {
        return sseError("c1 的回答失败了");
      }
      if (url.pathname === "/api/conversations/c1") {
        c1DetailCalls += 1;
        if (c1DetailCalls === 2) {
          await new Promise<void>((resolve) => {
            releaseOldLoad = resolve;
          });
        }
        return jsonResponse(detail("c1", "c1 的第一条消息"));
      }
      if (url.pathname === "/api/conversations/c2") {
        return jsonResponse(detail("c2", "c2 的第一条消息"));
      }
      return jsonResponse({ detail: "not found" }, 404);
    }),
  );

  renderChat("/recall/c1");
  await screen.findByText("c1 的第一条消息");
  fireEvent.change(screen.getByLabelText("回忆问题"), {
    target: { value: "这一问会失败" },
  });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));

  await screen.findByText("c1 的回答失败了");
  await waitFor(() => expect(releaseOldLoad).not.toBeNull());

  await act(async () => {
    navigateRef!("/recall/c2");
  });
  await screen.findByText("c2 的第一条消息");
  expect(screen.queryByText("c1 的回答失败了")).not.toBeInTheDocument();

  await act(async () => {
    releaseOldLoad?.();
    await new Promise((resolve) => setTimeout(resolve, 30));
  });

  expect(screen.getByText("c2 的第一条消息")).toBeInTheDocument();
  expect(screen.queryByText("回答失败，请重试")).not.toBeInTheDocument();
});

it("does not apply a failed send's late error onto a newer retry in the same conversation", async () => {
  let detailCalls = 0;
  let releaseOldLoad: (() => void) | null = null;
  let sendCount = 0;
  const card = {
    id: "card-1",
    diary_revision: 1,
    observation: "最近的一条观察",
    suggestions: ["再问一次"],
    evidence: [],
    range: { start: "2026-12-16", end: "2026-12-16", label: "最近更新", role: "primary" },
    status: "ready",
    created_at: "2026-12-17T10:00:00+00:00",
  };
  const cardDetail = { ...detail("c1", "c1 的第一条消息"), recent_card: card };

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/meta") {
        return jsonResponse({
          mode: "mock",
          model: "mock",
          web_search_enabled: false,
          diary: { first_date: null, last_date: null, count: 0 },
          limits: { max_message_chars: 4000, max_tool_calls: 4 },
        });
      }
      if (url.pathname === "/api/recent-card") {
        return jsonResponse({ card: null, status: "ready", diary_revision: 0 });
      }
      if (url.pathname === "/api/conversations/c1/messages" && method === "POST") {
        sendCount += 1;
        if (sendCount === 1) return sseError("第一次回答失败了");
        return jsonResponse(null);
      }
      if (url.pathname === "/api/conversations/c1") {
        detailCalls += 1;
        if (detailCalls === 2) {
          await new Promise<void>((resolve) => {
            releaseOldLoad = resolve;
          });
        }
        return jsonResponse(cardDetail);
      }
      return jsonResponse({ detail: "not found" }, 404);
    }),
  );

  renderChat("/recall/c1");
  await screen.findByText("c1 的第一条消息");
  for (const _ of [0, 1]) {
    const toggle = screen.queryByRole("button", { name: "展开最近卡" });
    if (toggle) fireEvent.click(toggle);
  }
  fireEvent.click(await screen.findByRole("button", { name: "再问一次" }));

  await screen.findByText("第一次回答失败了");
  await waitFor(() => expect(releaseOldLoad).not.toBeNull());

  for (const _ of [0, 1]) {
    const toggle = screen.queryByRole("button", { name: "展开最近卡" });
    if (toggle) fireEvent.click(toggle);
  }
  fireEvent.click(await screen.findByRole("button", { name: "再问一次" }));
  await waitFor(() => expect(sendCount).toBe(2));

  await act(async () => {
    releaseOldLoad?.();
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  await waitFor(() => expect(detailCalls).toBeGreaterThanOrEqual(3), { timeout: 2000 });

  expect(screen.queryByText("回答失败，请重试")).not.toBeInTheDocument();
});

it("does not apply a late conversation load after the route id changed", async () => {
  let releaseC1: (() => void) | null = null;
  const c1Response = new Promise<Response>((resolve) => {
    releaseC1 = () => resolve(jsonResponse(detail("c1", "c1 的迟到消息")));
  });
  let c1Calls = 0;

  vi.stubGlobal(
    "fetch",
    baseFetch({
      c1: () => {
        c1Calls += 1;
        if (c1Calls === 1) return c1Response;
        return jsonResponse(detail("c1", "c1 的迟到消息"));
      },
      c2: () => jsonResponse(detail("c2", "c2 的头消息")),
    }),
  );

  renderChat("/recall/c1");
  await waitFor(() => expect(c1Calls).toBe(1));

  await act(async () => {
    navigateRef!("/recall/c2");
  });
  await screen.findByText("c2 的头消息");

  await act(async () => {
    releaseC1?.();
    await new Promise((resolve) => setTimeout(resolve, 20));
  });

  expect(screen.getByText("c2 的头消息")).toBeInTheDocument();
  expect(screen.queryByText("c1 的迟到消息")).not.toBeInTheDocument();
});
