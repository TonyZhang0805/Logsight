import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import SettingsPage from "./SettingsPage";
import { DraftProvider, useDraft } from "../state/DraftContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let serverDraft: { entry_date: string; content: string; updated_at: string } | null = null;

beforeEach(() => {
  window.localStorage.clear();
  serverDraft = null;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/draft") {
        if (method === "PUT") {
          const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
          serverDraft = { ...body, updated_at: "2026-12-09T10:00:00+00:00" };
          return jsonResponse(serverDraft);
        }
        if (method === "DELETE") return new Response(null, { status: 204 });
        return jsonResponse(serverDraft);
      }
      if (url.pathname === "/api/data" && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      return jsonResponse(null);
    }),
  );
  vi.spyOn(window, "prompt").mockReturnValue("DELETE");
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function DraftProbe() {
  const { content } = useDraft();
  return <span data-testid="draft-content">{content}</span>;
}

it("clears shared and entry draft caches after deleting all data", async () => {
  window.localStorage.setItem(
    "logsight.draft.v1",
    JSON.stringify({
      entry_date: "2026-12-08",
      content: "还没写完的草稿",
      dirty: true,
      savedAt: null,
      updatedAt: null,
    }),
  );
  window.localStorage.setItem(
    "logsight.entry-draft.v1.entry-1",
    JSON.stringify({ content: "正在改的旧日记草稿", dirty: true, savedAt: null }),
  );

  render(
    <DraftProvider>
      <DraftProbe />
      <SettingsPage />
    </DraftProvider>,
  );

  expect(await screen.findByTestId("draft-content")).toHaveTextContent("还没写完的草稿");
  fireEvent.click(screen.getByRole("button", { name: "删除全部" }));

  expect(await screen.findByText("全部本地数据已删除。")).toBeInTheDocument();
  expect(window.localStorage.getItem("logsight.draft.v1")).toBeNull();
  expect(window.localStorage.getItem("logsight.entry-draft.v1.entry-1")).toBeNull();
  expect(screen.getByTestId("draft-content")).toHaveTextContent("");
});
