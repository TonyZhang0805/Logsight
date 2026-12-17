import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DraftProvider } from "../state/DraftContext";
import { todayLocal } from "../lib/date";
import JournalPage from "./JournalPage";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function plusDays(value: string, days: number): string {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

function page(items: Array<Record<string, unknown>>) {
  return jsonResponse({ items, total: items.length, page: 1, page_size: 10 });
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("keeps the newer search result when an older query resolves later", async () => {
  let releaseAlpha: (() => void) | null = null;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/draft") return jsonResponse(null);
      if (url.pathname === "/api/entries/available-date") {
        return jsonResponse({ date: "2026-12-16" });
      }
      if (url.pathname === "/api/entries/page") {
        const q = url.searchParams.get("q") ?? "";
        if (q === "a") {
          await new Promise<void>((resolve) => {
            releaseAlpha = resolve;
          });
          return page([
            {
              id: "a1",
              entry_date: "2026-12-16",
              content: "A 的旧结果",
              content_hash: "hash",
              created_at: "2026-12-16T10:00:00+00:00",
              updated_at: "2026-12-16T10:00:00+00:00",
            },
          ]);
        }
        if (q === "ab") {
          return page([
            {
              id: "ab1",
              entry_date: "2026-12-16",
              content: "AB 的新结果",
              content_hash: "hash",
              created_at: "2026-12-16T10:00:00+00:00",
              updated_at: "2026-12-16T10:00:00+00:00",
            },
          ]);
        }
        return page([
          {
            id: "all1",
            entry_date: "2026-12-16",
            content: "全部结果",
            content_hash: "hash",
            created_at: "2026-12-16T10:00:00+00:00",
            updated_at: "2026-12-16T10:00:00+00:00",
          },
        ]);
      }
      return jsonResponse(null);
    }),
  );

  render(
    <MemoryRouter>
      <DraftProvider>
        <JournalPage />
      </DraftProvider>
    </MemoryRouter>,
  );

  await screen.findByText("全部结果");
  const search = screen.getByPlaceholderText("搜索正文…");

  fireEvent.change(search, { target: { value: "a" } });
  await waitFor(() => expect(releaseAlpha).not.toBeNull());

  fireEvent.change(search, { target: { value: "ab" } });
  await screen.findByText("AB 的新结果");

  await act(async () => {
    releaseAlpha?.();
    await new Promise((resolve) => setTimeout(resolve, 20));
  });

  expect(search).toHaveValue("ab");
  expect(screen.getByText("AB 的新结果")).toBeInTheDocument();
  expect(screen.queryByText("A 的旧结果")).not.toBeInTheDocument();
});

it("clears the future-date warning after a save succeeds", async () => {
  const today = todayLocal();
  const future = plusDays(today, 1);
  const savedEntries: Array<Record<string, unknown>> = [];

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/draft") {
        if (method === "PUT") {
          const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
          return jsonResponse({ ...body, updated_at: "2026-12-17T10:00:00+00:00" });
        }
        if (method === "DELETE") return new Response(null, { status: 204 });
        return jsonResponse(null);
      }
      if (url.pathname === "/api/entries/available-date") {
        return jsonResponse({ date: today });
      }
      if (url.pathname === "/api/entries/page") return page(savedEntries);
      if (url.pathname === "/api/entries" && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
        const saved = {
          id: "entry-1",
          entry_date: body.entry_date,
          content: body.content,
          content_hash: "hash",
          created_at: "2026-12-17T10:00:00+00:00",
          updated_at: "2026-12-17T10:00:00+00:00",
        };
        savedEntries.push(saved);
        return jsonResponse(saved, 201);
      }
      if (url.pathname === "/api/entries") return jsonResponse([]);
      return jsonResponse(null);
    }),
  );

  render(
    <MemoryRouter>
      <DraftProvider>
        <JournalPage />
      </DraftProvider>
    </MemoryRouter>,
  );

  await screen.findByText("还没有日记。写下第一篇，或先运行语料导入。");
  fireEvent.change(screen.getByLabelText("日记正文"), {
    target: { value: "这篇已经写完可以保存" },
  });
  fireEvent.change(screen.getByLabelText("日期"), { target: { value: future } });
  expect(
    await screen.findByText("不能选择未来的日期，只能写今天或更早的日记。"),
  ).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "保存日记" }));

  await waitFor(() =>
    expect(
      screen.queryByText("不能选择未来的日期，只能写今天或更早的日记。"),
    ).not.toBeInTheDocument(),
  );
  expect(await screen.findByText(/已保存；最近卡会更新/)).toBeInTheDocument();
});
