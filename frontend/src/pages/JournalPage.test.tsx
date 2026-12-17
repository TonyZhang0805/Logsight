import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import JournalPage from "./JournalPage";
import { DraftProvider } from "../state/DraftContext";
import type { Entry } from "../api";
import { todayLocal } from "../lib/date";


function plusDays(value: string, days: number): string {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function entry(index: number): Entry {
  return {
    id: `entry-${index}`,
    entry_date: `2026-01-${String(index).padStart(2, "0")}`,
    content: `第 ${index} 篇日记`,
    content_hash: `hash-${index}`,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

const allEntries = Array.from({ length: 25 }, (_, index) => entry(index + 1));

beforeEach(() => {
  window.localStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/draft") {
        if (init?.method === "PUT") {
          const body = JSON.parse(String(init.body)) as Record<string, unknown>;
          return jsonResponse({ ...body, updated_at: "2026-12-09T10:00:00+00:00" });
        }
        if (init?.method === "DELETE") return new Response(null, { status: 204 });
        return jsonResponse(null);
      }
      if (url.pathname === "/api/entries") {
        const from = url.searchParams.get("from");
        const to = url.searchParams.get("to");
        return jsonResponse(
          allEntries.filter(
            (item) =>
              (!from || item.entry_date >= from) && (!to || item.entry_date <= to),
          ),
        );
      }
      if (url.pathname === "/api/entries/page") {
        const page = Number(url.searchParams.get("page") ?? "1");
        const pageSize = Number(url.searchParams.get("page_size") ?? "10");
        const start = (page - 1) * pageSize;
        return jsonResponse({
          items: allEntries.slice(start, start + pageSize),
          total: allEntries.length,
          page,
          page_size: pageSize,
        });
      }
      return jsonResponse([]);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("JournalPage pagination", () => {
  it("shows ten entries per page and clamps list previews", async () => {
    render(
      <MemoryRouter>
        <DraftProvider>
          <JournalPage />
        </DraftProvider>
      </MemoryRouter>,
    );

    await screen.findByText("第 1 篇日记");
    expect(screen.getAllByText(/第 \d+ 篇日记/)).toHaveLength(10);
    expect(screen.getByText(/第 1 \/ 3 页 · 共 25 篇/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "首页" })).toBeDisabled();
    expect(screen.getAllByText("第 1 篇日记")[0]).toHaveClass("entry-preview");
  });

  it("warns when the composer date already has a diary", async () => {
    render(
      <MemoryRouter>
        <DraftProvider>
          <JournalPage />
        </DraftProvider>
      </MemoryRouter>,
    );

    await screen.findByText("第 1 篇日记");
    const dateInput = screen.getByLabelText("日期") as HTMLInputElement;
    const previousDate = dateInput.value;
    const conflictDate = allEntries.find(
      (item) => item.entry_date !== previousDate,
    )!.entry_date;

    fireEvent.change(dateInput, { target: { value: conflictDate } });

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText(`${conflictDate} 已有日记`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "退出" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByLabelText("日期")).toHaveValue(previousDate);
  });

  it("moves one page and jumps directly to a page number", async () => {
    render(
      <MemoryRouter>
        <DraftProvider>
          <JournalPage />
        </DraftProvider>
      </MemoryRouter>,
    );

    await screen.findByText("第 1 篇日记");
    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    await waitFor(() => expect(screen.getByText(/第 2 \/ 3 页/)).toBeInTheDocument());
    expect(screen.getByText("第 11 篇日记")).toBeInTheDocument();

    const input = screen.getByLabelText("输入页码");
    fireEvent.change(input, { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "跳转" }));
    await waitFor(() => expect(screen.getByText(/第 3 \/ 3 页/)).toBeInTheDocument());
    expect(screen.getAllByText(/第 \d+ 篇日记/)).toHaveLength(5);
    expect(screen.getByRole("button", { name: "末页" })).toBeDisabled();
  });
});


describe("JournalPage save interaction", () => {
  it("locks the composer while a save request is pending", async () => {
    const baseFetch = vi.mocked(fetch);
    let releaseSave!: () => void;
    const gate = new Promise<void>((resolve) => {
      releaseSave = resolve;
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/api/entries" && init?.method === "POST") {
          await gate;
          return jsonResponse(
            {
              id: "entry-new",
              entry_date: "2026-12-09",
              content: "保存期间的新内容",
              content_hash: "new-hash",
              created_at: "2026-12-09T10:00:00+00:00",
              updated_at: "2026-12-09T10:00:00+00:00",
            },
            201,
          );
        }
        return baseFetch(input, init);
      }),
    );

    render(
      <MemoryRouter>
        <DraftProvider>
          <JournalPage />
        </DraftProvider>
      </MemoryRouter>,
    );

    await screen.findByText("第 1 篇日记");
    const textarea = screen.getByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "保存期间的新内容" } });
    fireEvent.click(screen.getByRole("button", { name: "保存日记" }));

    await waitFor(() => expect(textarea).toHaveProperty("readOnly", true));
    expect(screen.getByLabelText("日期")).toBeDisabled();

    releaseSave();
    await waitFor(() => expect(textarea).toHaveValue(""));
  });
});


it("does not allow choosing a future date", async () => {
  render(
    <MemoryRouter>
      <DraftProvider>
        <JournalPage />
      </DraftProvider>
    </MemoryRouter>,
  );

  await screen.findByText("第 1 篇日记");
  const dateInput = screen.getByLabelText("日期");
  const today = todayLocal();
  expect(dateInput).toHaveAttribute("max", today);

  fireEvent.change(dateInput, { target: { value: plusDays(today, 1) } });

  expect(
    await screen.findByText("不能选择未来的日期，只能写今天或更早的日记。"),
  ).toBeInTheDocument();
  expect(dateInput).toHaveValue(today);
});
