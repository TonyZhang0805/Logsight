import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DraftProvider, useDraft } from "../state/DraftContext";
import SettingsPage from "./SettingsPage";
import WritePage from "./WritePage";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function draftEditor() {
  function Editor() {
    const { content, setContent } = useDraft();
    return (
      <textarea
        aria-label="草稿编辑"
        value={content}
        onChange={(event) => setContent(event.target.value)}
      />
    );
  }
  return <Editor />;
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("waits for an autosave of the old date before saving an entry for the new date", async () => {
  let serverDraft: { entry_date: string; content: string; updated_at: string } | null = null;
  let releaseOldPut: (() => void) | null = null;
  let putCount = 0;
  let postCount = 0;
  let draftGetCount = 0;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/draft") {
        if (method === "PUT") {
          putCount += 1;
          const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
          if (putCount === 1) {
            await new Promise<void>((resolve) => {
              releaseOldPut = resolve;
            });
          }
          serverDraft = {
            ...body,
            updated_at: "2026-12-17T10:00:00+00:00",
          };
          return jsonResponse(serverDraft);
        }
        if (method === "DELETE") {
          serverDraft = null;
          return new Response(null, { status: 204 });
        }
        draftGetCount += 1;
        return jsonResponse(serverDraft);
      }
      if (url.pathname === "/api/entries/available-date") {
        return jsonResponse({ date: "2026-12-16" });
      }
      if (url.pathname === "/api/entries" && method === "POST") {
        postCount += 1;
        const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
        serverDraft = null;
        return jsonResponse(
          {
            id: "entry-1",
            entry_date: body.entry_date,
            content: body.content,
            content_hash: "hash",
            created_at: "2026-12-17T10:00:00+00:00",
            updated_at: "2026-12-17T10:00:00+00:00",
          },
          201,
        );
      }
      if (url.pathname === "/api/entries") return jsonResponse([]);
      return jsonResponse(null);
    }),
  );

  function renderApp() {
    return render(
      <MemoryRouter initialEntries={["/write"]}>
        <DraftProvider>
          <Routes>
            <Route path="/" element={<div>home</div>} />
            <Route path="/write" element={<WritePage />} />
          </Routes>
        </DraftProvider>
      </MemoryRouter>,
    );
  }

  const first = renderApp();
  const textarea = await screen.findByLabelText("日记正文");
  await waitFor(() => expect(draftGetCount).toBe(1));
  await waitFor(() => expect(screen.getByLabelText("日期")).toHaveValue("2026-12-16"));

  fireEvent.change(textarea, { target: { value: "旧内容" } });
  await waitFor(() => expect(putCount).toBe(1), { timeout: 2000 });

  fireEvent.change(screen.getByLabelText("日期"), { target: { value: "2026-12-15" } });
  await waitFor(() => expect(screen.getByLabelText("日期")).toHaveValue("2026-12-15"));

  fireEvent.click(screen.getByRole("button", { name: "保存日记" }));
  await act(async () => {
    await Promise.resolve();
  });
  expect(postCount).toBe(0);

  await act(async () => {
    releaseOldPut?.();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await screen.findByText("home");
  expect(postCount).toBe(1);
  expect(serverDraft).toBeNull();

  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  expect(serverDraft).toBeNull();

  first.unmount();
  renderApp();
  const reloaded = await screen.findByLabelText("日记正文");
  await waitFor(() => expect(reloaded).toHaveValue(""));
});

it("waits for the in-flight autosave before deleting all data", async () => {
  let serverDraft: { entry_date: string; content: string; updated_at: string } | null = null;
  let releasePut: (() => void) | null = null;
  let putCount = 0;
  let deleteDataCount = 0;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === "/api/draft") {
        if (method === "PUT") {
          putCount += 1;
          const body = JSON.parse(String(init?.body)) as { entry_date: string; content: string };
          if (putCount === 1) {
            await new Promise<void>((resolve) => {
              releasePut = resolve;
            });
          }
          serverDraft = {
            ...body,
            updated_at: "2026-12-17T10:00:00+00:00",
          };
          return jsonResponse(serverDraft);
        }
        if (method === "DELETE") {
          serverDraft = null;
          return new Response(null, { status: 204 });
        }
        return jsonResponse(serverDraft);
      }
      if (url.pathname === "/api/entries/available-date") {
        return jsonResponse({ date: "2026-12-16" });
      }
      if (url.pathname === "/api/data" && method === "DELETE") {
        deleteDataCount += 1;
        serverDraft = null;
        return new Response(null, { status: 204 });
      }
      return jsonResponse(null);
    }),
  );
  vi.spyOn(window, "prompt").mockReturnValue("DELETE");

  render(
    <DraftProvider>
      {draftEditor()}
      <SettingsPage />
    </DraftProvider>,
  );

  const editor = await screen.findByLabelText("草稿编辑");
  await waitFor(() => expect(editor).toHaveValue(""));
  fireEvent.change(editor, { target: { value: "删除前的草稿" } });
  await waitFor(() => expect(putCount).toBe(1), { timeout: 2000 });

  fireEvent.click(screen.getByRole("button", { name: "删除全部" }));
  await act(async () => {
    await Promise.resolve();
  });
  expect(deleteDataCount).toBe(0);

  await act(async () => {
    releasePut?.();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await screen.findByText("全部本地数据已删除。");
  expect(deleteDataCount).toBe(1);
  expect(serverDraft).toBeNull();
  expect(screen.getByLabelText("草稿编辑")).toHaveValue("");

  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  expect(serverDraft).toBeNull();
});
