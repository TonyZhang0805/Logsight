import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import ChatPage from "./ChatPage";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("aborts the message stream when leaving the chat", async () => {
  let postSignal: AbortSignal | null | undefined;
  let streamController: ReadableStreamDefaultController<Uint8Array> | undefined;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    if (url.pathname === "/api/conversations/c1") {
      return jsonResponse({
        conversation: {
          id: "c1",
          title: "新回忆",
          created_at: "2026-12-17T10:00:00+00:00",
          updated_at: "2026-12-17T10:00:00+00:00",
          message_count: 0,
        },
        messages: [],
        recent_card: null,
      });
    }
    if (url.pathname === "/api/conversations/c1/messages") {
      postSignal = init?.signal;
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          streamController = controller;
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    }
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
    return jsonResponse(null);
  });
  vi.stubGlobal("fetch", fetchMock);

  const view = render(
    <MemoryRouter initialEntries={["/recall/c1"]}>
      <Routes>
        <Route path="/recall/:id" element={<ChatPage />} />
      </Routes>
    </MemoryRouter>,
  );

  const textarea = await screen.findByLabelText("回忆问题");
  await waitFor(() => expect(screen.getByRole("button", { name: "发送" })).toBeInTheDocument());
  fireEvent.change(textarea, { target: { value: "一个测试问题" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));

  await waitFor(() => expect(postSignal).toBeTruthy());
  expect(postSignal?.aborted).toBe(false);

  view.unmount();

  expect(postSignal?.aborted).toBe(true);
  streamController?.error(new DOMException("Aborted", "AbortError"));
});
