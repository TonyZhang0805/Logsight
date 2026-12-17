import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ChatPage from "./ChatPage";

const encoder = new TextEncoder();

let pageScrollY = 0;
let pageScrollHeight = 3000;

beforeEach(() => {
  pageScrollY = 0;
  pageScrollHeight = 3000;
  Object.defineProperty(window, "innerHeight", { configurable: true, value: 800 });
  Object.defineProperty(window, "scrollY", { configurable: true, get: () => pageScrollY });
  Object.defineProperty(document.documentElement, "scrollHeight", {
    configurable: true,
    get: () => pageScrollHeight,
  });
  document.documentElement.scrollTop = 0;
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function message(id: string, role: "user" | "assistant", content: string) {
  return {
    id,
    role,
    content,
    status: "complete",
    evidence: [],
    used_ranges: [],
    web_sources: [],
    web_searches: null,
    created_at: "2026-12-17T10:00:00+00:00",
  };
}

function sse(event: string, data: unknown): Uint8Array {
  return encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
}

function conversationDetail(saved: boolean, answer: string) {
  return {
    conversation: {
      id: "c1",
      title: "滚动测试",
      created_at: "2026-12-17T10:00:00+00:00",
      updated_at: "2026-12-17T10:00:00+00:00",
      message_count: saved ? 3 : 1,
    },
    messages: saved
      ? [
          message("old", "assistant", "旧消息"),
          message("question", "user", "新问题"),
          message("answer", "assistant", answer),
        ]
      : [message("old", "assistant", "旧消息")],
    recent_card: null,
  };
}

function stubChatFetch() {
  let saved = false;
  let answer = "";
  let streamController: ReadableStreamDefaultController<Uint8Array> | null = null;

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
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
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          streamController = controller;
        },
      });
      return new Response(body, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    }
    if (url.pathname === "/api/conversations/c1") {
      return jsonResponse(conversationDetail(saved, answer));
    }
    return jsonResponse(null);
  });
  vi.stubGlobal("fetch", fetchMock);

  return {
    controller: () => streamController,
    saveAnswer(text: string) {
      saved = true;
      answer = text;
    },
  };
}

function renderChat() {
  return render(
    <MemoryRouter initialEntries={["/recall/c1"]}>
      <Routes>
        <Route path="/recall/:id" element={<ChatPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function sendQuestion(text: string) {
  fireEvent.change(screen.getByLabelText("回忆问题"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
}

it("follows a stream at the page bottom without fighting a deliberate scroll-up", async () => {
  const chat = stubChatFetch();
  renderChat();

  await screen.findByText("旧消息");
  await waitFor(() => expect(document.documentElement.scrollTop).toBe(3000));

  await sendQuestion("新问题");
  await waitFor(() => expect(chat.controller()).not.toBeNull());

  // The reader scrolls up while the answer is still streaming.
  await act(async () => {
    pageScrollY = 0;
    document.documentElement.scrollTop = 0;
    window.dispatchEvent(new Event("scroll"));
  });

  pageScrollHeight = 3400;
  await act(async () => {
    chat.controller()!.enqueue(sse("token", { text: "新回答" }));
  });
  await waitFor(() => expect(screen.getByText(/新回答/)).toBeInTheDocument());
  expect(document.documentElement.scrollTop).toBe(0);

  // Returning to the follow zone resumes following on the next chunk.
  await act(async () => {
    pageScrollY = 2600;
    window.dispatchEvent(new Event("scroll"));
  });
  pageScrollHeight = 3600;
  await act(async () => {
    chat.controller()!.enqueue(sse("token", { text: "继续" }));
  });
  await waitFor(() => expect(screen.getByText(/新回答继续/)).toBeInTheDocument());
  await waitFor(() => expect(document.documentElement.scrollTop).toBe(3600));

  chat.saveAnswer("新回答继续");
  await act(async () => {
    chat.controller()!.enqueue(sse("replace", { text: "新回答继续" }));
    chat.controller()!.enqueue(sse("done", { message_id: "answer" }));
    chat.controller()!.close();
  });
  await screen.findByRole("button", { name: "发送" });
  expect(document.documentElement.scrollTop).toBe(3600);
});

it("resumes following when a new question is sent after scrolling up", async () => {
  const chat = stubChatFetch();
  renderChat();

  await screen.findByText("旧消息");
  await waitFor(() => expect(document.documentElement.scrollTop).toBe(3000));

  await act(async () => {
    pageScrollY = 0;
    document.documentElement.scrollTop = 0;
    window.dispatchEvent(new Event("scroll"));
  });
  expect(document.documentElement.scrollTop).toBe(0);

  await sendQuestion("另一个问题");
  await waitFor(() => expect(chat.controller()).not.toBeNull());
  await waitFor(() => expect(document.documentElement.scrollTop).toBe(3000));

  await act(async () => {
    chat.controller()!.close();
  });
});

it("does not resume following when a content shrink clamps the page to the bottom", async () => {
  const chat = stubChatFetch();
  renderChat();

  await screen.findByText("旧消息");
  await sendQuestion("问一个长问题");
  await waitFor(() => expect(chat.controller()).not.toBeNull());

  // The reader deliberately scrolls partway up from the bottom of a long draft.
  pageScrollHeight = 3000;
  pageScrollY = 1200;
  document.documentElement.scrollTop = 1200;
  await act(async () => {
    window.dispatchEvent(new Event("scroll"));
  });

  // A draft retract/final reload shortens the page. The browser clamps scrollY
  // to the new maximum (the bottom) and fires a scroll event; this is not the
  // reader returning to the bottom.
  pageScrollHeight = 1700;
  pageScrollY = 900;
  document.documentElement.scrollTop = 900;
  await act(async () => {
    window.dispatchEvent(new Event("scroll"));
  });

  pageScrollHeight = 2400;
  await act(async () => {
    chat.controller()!.enqueue(sse("token", { text: "新的说法" }));
  });
  await waitFor(() => expect(screen.getByText(/新的说法/)).toBeInTheDocument());
  expect(document.documentElement.scrollTop).toBe(900);

  await act(async () => {
    chat.controller()!.close();
  });
});

it("hides checking status and uses the natural retract notice", async () => {
  const chat = stubChatFetch();
  renderChat();

  await screen.findByText("旧消息");
  await sendQuestion("问一个问题");
  await waitFor(() => expect(chat.controller()).not.toBeNull());

  await act(async () => {
    chat.controller()!.enqueue(
      sse("status", { stage: "checking", detail: "我在核对这句话" }),
    );
  });
  expect(screen.getByText("我在看该翻哪段日记…")).toBeInTheDocument();
  expect(screen.queryByText("我在核对这句话")).not.toBeInTheDocument();

  await act(async () => {
    chat.controller()!.enqueue(sse("draft", { state: "start" }));
    chat.controller()!.enqueue(sse("token", { text: "这是一句草稿" }));
  });
  await waitFor(() => expect(screen.getByText(/这是一句草稿/)).toBeInTheDocument());
  expect(screen.queryByText("草稿 · 核对中")).not.toBeInTheDocument();

  await act(async () => {
    chat.controller()!.enqueue(sse("retract", {}));
  });
  await waitFor(() =>
    expect(screen.getByText("刚才那句和日记原文没对上，我重新说。")).toBeInTheDocument(),
  );
  expect(screen.queryByText(/核对/)).not.toBeInTheDocument();

  await act(async () => {
    chat.controller()!.close();
  });
  await screen.findByRole("button", { name: "发送" });
});
