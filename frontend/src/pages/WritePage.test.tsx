import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WritePage from "./WritePage";
import { DraftProvider, useDraft } from "../state/DraftContext";
import type { Draft, Entry } from "../api";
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

let serverDraft: Draft | null = null;
let existingEntries: Entry[] = [];
let saveGate: Promise<void> | null = null;
let releaseSave: (() => void) | null = null;

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  serverDraft = null;
  existingEntries = [];
  saveGate = null;
  releaseSave = null;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/draft") {
        if (method === "PUT") {
          const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
          serverDraft = {
            entry_date: body.entry_date,
            content: body.content,
            updated_at: "2026-12-09T10:00:00+00:00",
          };
          return jsonResponse(serverDraft);
        }
        if (method === "DELETE") {
          serverDraft = null;
          return new Response(null, { status: 204 });
        }
        return jsonResponse(serverDraft);
      }
      if (url.pathname === "/api/entries" && method === "GET") {
        const from = url.searchParams.get("from");
        const to = url.searchParams.get("to");
        return jsonResponse(
          existingEntries.filter(
            (item) =>
              (!from || item.entry_date >= from) && (!to || item.entry_date <= to),
          ),
        );
      }
      if (url.pathname === "/api/entries" && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
        if (saveGate) await saveGate;
        serverDraft = null;
        return jsonResponse(
          {
            id: "entry-1",
            entry_date: body.entry_date,
            content: body.content,
            content_hash: "hash",
            created_at: "2026-12-09T10:00:00+00:00",
            updated_at: "2026-12-09T10:00:00+00:00",
          },
          201,
        );
      }
      return jsonResponse([]);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function ListProbe() {
  const { entryDate, content } = useDraft();
  return (
    <div>
      <span data-testid="probe-content">{content}</span>
      <span data-testid="probe-date">{entryDate}</span>
      <Link to="/write">去写</Link>
    </div>
  );
}

function renderWritingApp() {
  return render(
    <MemoryRouter initialEntries={["/write"]}>
      <DraftProvider>
        <Routes>
          <Route path="/" element={<ListProbe />} />
          <Route path="/write" element={<WritePage />} />
        </Routes>
      </DraftProvider>
    </MemoryRouter>,
  );
}

describe("WritePage draft persistence", () => {
  it("keeps the same draft when moving between the list and the focus page", async () => {
    renderWritingApp();

    const textarea = await screen.findByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "写了一半的日记" } });
    fireEvent.change(screen.getByLabelText("日期"), { target: { value: "2026-12-08" } });
    await waitFor(() => expect(screen.getByLabelText("日期")).toHaveValue("2026-12-08"));

    fireEvent.click(screen.getByRole("link", { name: "← 回到日记" }));

    expect(await screen.findByTestId("probe-content")).toHaveTextContent("写了一半的日记");
    expect(screen.getByTestId("probe-date")).toHaveTextContent("2026-12-08");

    fireEvent.click(screen.getByRole("link", { name: "去写" }));

    expect(await screen.findByLabelText("日记正文")).toHaveValue("写了一半的日记");
  });

  it("restores a server draft after the app restarts", async () => {
    serverDraft = {
      entry_date: "2026-12-08",
      content: "重启之后也要在。",
      updated_at: "2026-12-09T09:30:00+00:00",
    };

    renderWritingApp();

    expect(await screen.findByDisplayValue("重启之后也要在。")).toBeInTheDocument();
    expect(screen.getByLabelText("日期")).toHaveValue("2026-12-08");
  });

  it("autosaves the draft and restores it after a remount", async () => {
    const view = renderWritingApp();

    const textarea = await screen.findByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "自动保存中的草稿" } });

    await waitFor(() => expect(serverDraft?.content).toBe("自动保存中的草稿"), {
      timeout: 2000,
    });

    view.unmount();
    renderWritingApp();

    expect(await screen.findByDisplayValue("自动保存中的草稿")).toBeInTheDocument();
  });

  it("clears a clean cached draft when the server has already saved it", async () => {
    window.localStorage.setItem(
      "logsight.draft.v1",
      JSON.stringify({
        entry_date: "2026-12-09",
        content: "已经保存过的旧草稿",
        dirty: false,
        savedAt: "2026-12-09T08:00:00+00:00",
        updatedAt: "2026-12-09T08:00:00+00:00",
      }),
    );

    renderWritingApp();

    await waitFor(() => expect(screen.getByLabelText("日记正文")).toHaveValue(""));
    const fetchMock = vi.mocked(fetch);
    expect(
      fetchMock.mock.calls.some(([, init]) => init?.method === "PUT"),
    ).toBe(false);
  });

  it("warns when the chosen date already has a diary and can exit", async () => {
    renderWritingApp();

    const textarea = await screen.findByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "想写给另一个日期" } });
    const dateInput = screen.getByLabelText("日期") as HTMLInputElement;
    const previousDate = dateInput.value;
    const conflictDate = previousDate === "2026-12-14" ? "2026-12-13" : "2026-12-14";
    existingEntries = [
      {
        id: "existing-1",
        entry_date: conflictDate,
        content: "这一天已经写过了。",
        content_hash: "existing-hash",
        created_at: "2026-12-14T10:00:00+00:00",
        updated_at: "2026-12-14T10:00:00+00:00",
      },
    ];

    fireEvent.change(dateInput, { target: { value: conflictDate } });

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText(`${conflictDate} 已有日记`)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "编辑当天日记" })).toHaveAttribute(
      "href",
      "/write/existing-1",
    );

    fireEvent.click(screen.getByRole("button", { name: "退出" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByLabelText("日期")).toHaveValue(previousDate);
    expect(screen.getByLabelText("日记正文")).toHaveValue("想写给另一个日期");
  });

  it("saves the entry and clears the shared draft", async () => {
    renderWritingApp();

    const textarea = await screen.findByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "这篇写完了" } });
    fireEvent.change(screen.getByLabelText("日期"), { target: { value: "2026-03-02" } });
    await waitFor(() => expect(screen.getByLabelText("日期")).toHaveValue("2026-03-02"));

    fireEvent.click(screen.getByRole("button", { name: "保存日记" }));

    await waitFor(() =>
      expect(screen.getByTestId("probe-content").textContent).toBe(""),
    );
    expect(serverDraft).toBeNull();

    const fetchMock = vi.mocked(fetch);
    const postCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        String(input).includes("/api/entries") && init?.method === "POST",
    );
    expect(JSON.parse(String(postCall?.[1]?.body))).toEqual({
      entry_date: "2026-03-02",
      content: "这篇写完了",
    });
  });
});


it("locks the writing fields while the save request is still pending", async () => {
  saveGate = new Promise<void>((resolve) => {
    releaseSave = resolve;
  });
  renderWritingApp();

  const textarea = await screen.findByLabelText("日记正文");
  fireEvent.change(textarea, { target: { value: "这篇写完了" } });
  fireEvent.click(screen.getByRole("button", { name: "保存日记" }));

  await waitFor(() => expect(textarea).toHaveProperty("readOnly", true));
  expect(screen.getByLabelText("日期")).toBeDisabled();

  releaseSave?.();
  await waitFor(() => expect(screen.getByTestId("probe-content")).toHaveTextContent(""));
});


it("does not allow choosing a future date", async () => {
  renderWritingApp();

  const dateInput = await screen.findByLabelText("日期");
  const today = todayLocal();
  expect(dateInput).toHaveAttribute("max", today);

  fireEvent.change(dateInput, { target: { value: plusDays(today, 1) } });

  expect(
    await screen.findByText("不能选择未来的日期，只能写今天或更早的日记。"),
  ).toBeInTheDocument();
  expect(dateInput).toHaveValue(today);
});
