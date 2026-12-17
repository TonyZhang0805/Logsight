import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DraftProvider } from "../state/DraftContext";
import EditEntryPage from "./EditEntryPage";
import EntryPage from "./EntryPage";
import JournalPage from "./JournalPage";
import WritePage from "./WritePage";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("refreshes the list and shows the flash when a new diary finishes saving after returning", async () => {
  let serverEntries: Array<Record<string, unknown>> = [];
  let releasePost: (() => void) | null = null;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/draft") {
        if (method === "PUT") {
          const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
          return jsonResponse({
            ...body,
            updated_at: "2026-12-17T10:00:00+00:00",
          });
        }
        if (method === "DELETE") return new Response(null, { status: 204 });
        return jsonResponse(null);
      }
      if (url.pathname === "/api/entries/available-date") {
        return jsonResponse({ date: "2026-12-15" });
      }
      if (url.pathname === "/api/entries/page") {
        return jsonResponse({
          items: serverEntries,
          total: serverEntries.length,
          page: 1,
          page_size: 10,
        });
      }
      if (url.pathname === "/api/entries" && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
        await new Promise<void>((resolve) => {
          releasePost = resolve;
        });
        serverEntries = [
          {
            id: "entry-1",
            entry_date: body.entry_date,
            content: body.content,
            content_hash: "hash",
            created_at: "2026-12-17T10:00:00+00:00",
            updated_at: "2026-12-17T10:00:00+00:00",
          },
        ];
        return jsonResponse(serverEntries[0], 201);
      }
      if (url.pathname === "/api/entries") return jsonResponse([]);
      return jsonResponse(null);
    }),
  );

  render(
    <MemoryRouter initialEntries={["/write"]}>
      <DraftProvider>
        <Routes>
          <Route path="/" element={<JournalPage />} />
          <Route path="/write" element={<WritePage />} />
        </Routes>
      </DraftProvider>
    </MemoryRouter>,
  );

  const textarea = await screen.findByLabelText("日记正文");
  await waitFor(() => expect(screen.getByLabelText("日期")).toHaveValue("2026-12-15"));
  fireEvent.change(textarea, { target: { value: "写完后才回到列表" } });
  fireEvent.click(screen.getByRole("button", { name: "保存日记" }));
  await waitFor(() => expect(releasePost).not.toBeNull());

  fireEvent.click(screen.getByRole("link", { name: "← 回到日记" }));
  await screen.findByText("还没有日记。写下第一篇，或先运行语料导入。");

  await act(async () => {
    releasePost?.();
  });

  expect(await screen.findByText("写完后才回到列表")).toBeInTheDocument();
  expect(await screen.findByText(/已保存；最近卡会更新/)).toBeInTheDocument();
});

it("reloads the entry and shows the flash when an edit finishes after returning", async () => {
  let serverEntry = {
    id: "e1",
    entry_date: "2026-12-14",
    content: "旧的原文",
    content_hash: "hash-old",
    created_at: "2026-12-14T10:00:00+00:00",
    updated_at: "2026-12-14T10:00:00+00:00",
  };
  let releasePatch: (() => void) | null = null;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/entries/e1" && method === "GET") {
        return jsonResponse(serverEntry);
      }
      if (url.pathname === "/api/entries/e1" && method === "PATCH") {
        const body = JSON.parse(String(init?.body)) as { content: string };
        await new Promise<void>((resolve) => {
          releasePatch = resolve;
        });
        serverEntry = { ...serverEntry, content: body.content, content_hash: "hash-new" };
        return jsonResponse(serverEntry);
      }
      if (url.pathname === "/api/entries/e1/draft") {
        if (method === "PUT") {
          const body = JSON.parse(String(init?.body)) as {
            content: string;
            base_content_hash?: string;
          };
          if (body.base_content_hash && body.base_content_hash !== serverEntry.content_hash) {
            return jsonResponse({ detail: "这篇日记已经更新，请重新打开编辑" }, 409);
          }
          return jsonResponse({
            content: body.content,
            updated_at: "2026-12-17T10:00:00+00:00",
          });
        }
        if (method === "DELETE") return new Response(null, { status: 204 });
        return jsonResponse(null);
      }
      return jsonResponse(null);
    }),
  );

  render(
    <MemoryRouter initialEntries={["/write/e1"]}>
      <Routes>
        <Route path="/write/:entryId" element={<EditEntryPage />} />
        <Route path="/entries/:id" element={<EntryPage />} />
      </Routes>
    </MemoryRouter>,
  );

  const textarea = await screen.findByLabelText("日记正文");
  await waitFor(() => expect(textarea).toHaveValue("旧的原文"));
  fireEvent.change(textarea, { target: { value: "改好的新原文" } });
  fireEvent.click(screen.getByRole("button", { name: "保存修改" }));
  await waitFor(() => expect(releasePatch).not.toBeNull());

  fireEvent.click(screen.getByRole("link", { name: "← 查看日记" }));
  expect(await screen.findByText("旧的原文")).toBeInTheDocument();

  await act(async () => {
    releasePatch?.();
  });

  expect(await screen.findByText("改好的新原文")).toBeInTheDocument();
  expect(await screen.findByText("已经保存修改。")).toBeInTheDocument();
});
