import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import EntryPage from "./EntryPage";
import EditEntryPage from "./EditEntryPage";
import type { Entry, EntryDraft } from "../api";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let entry: Entry;
let draft: EntryDraft | null;

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  entry = {
    id: "entry-1",
    entry_date: "2026-12-14",
    content: "这是原来的日记。",
    content_hash: "hash-1",
    created_at: "2026-12-14T10:00:00+00:00",
    updated_at: "2026-12-14T10:00:00+00:00",
  };
  draft = null;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";

      if (url.pathname === "/api/entries/entry-1") {
        if (method === "PATCH") {
          const body = JSON.parse(String(init?.body)) as { content: string };
          entry = {
            ...entry,
            content: body.content,
            content_hash: `hash-${Date.now()}`,
            updated_at: new Date().toISOString(),
          };
          draft = null;
          return jsonResponse(entry);
        }
        return jsonResponse(entry);
      }

      if (url.pathname === "/api/entries/entry-1/draft") {
        if (method === "PUT") {
          const body = JSON.parse(String(init?.body)) as {
            content: string;
            base_content_hash?: string;
          };
          if (body.base_content_hash && body.base_content_hash !== entry.content_hash) {
            return jsonResponse({ detail: "这篇日记已经更新，请重新打开编辑" }, 409);
          }
          if (body.content.trim() === entry.content.trim()) {
            draft = null;
            return jsonResponse(null);
          }
          draft = {
            content: body.content,
            updated_at: "2026-12-15T01:30:00+00:00",
          };
          return jsonResponse(draft);
        }
        if (method === "DELETE") {
          draft = null;
          return new Response(null, { status: 204 });
        }
        return jsonResponse(draft);
      }

      return jsonResponse([]);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderApp() {
  return render(
    <MemoryRouter initialEntries={[`/write/${entry.id}`]}>
      <Routes>
        <Route path="/write/:entryId" element={<EditEntryPage />} />
        <Route path="/entries/:id" element={<EntryPage />} />
        <Route path="/" element={<div>日记列表</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("editing an existing diary entry", () => {
  it("edits in the focus page and keeps unsaved changes separate from the original", async () => {
    renderApp();

    const textarea = await screen.findByLabelText("日记正文");
    expect(textarea).toHaveValue("这是原来的日记。");
    expect(screen.getByRole("heading", { name: "这一天，慢慢改。" })).toBeInTheDocument();
    expect(screen.getByText("2026-12-14")).toBeInTheDocument();

    fireEvent.change(textarea, { target: { value: "改到一半的内容" } });
    expect(screen.getByRole("button", { name: "保存修改" })).toBeEnabled();
    await waitFor(() => expect(draft?.content).toBe("改到一半的内容"), { timeout: 2000 });
    expect(entry.content).toBe("这是原来的日记。");

    fireEvent.click(screen.getByRole("link", { name: "← 查看日记" }));

    expect(await screen.findByText("这是原来的日记。")).toBeInTheDocument();
    expect(screen.queryByText("改到一半的内容")).not.toBeInTheDocument();
    expect(screen.getByText(/还没保存的修改/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: /继续编辑/ }));

    const resumed = await screen.findByLabelText("日记正文");
    await waitFor(() => expect(resumed).toHaveValue("改到一半的内容"));
  });

  it("restores an unsaved edit after the editor is reopened", async () => {
    const view = renderApp();

    const textarea = await screen.findByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "重启后接着改" } });
    await waitFor(() => expect(draft?.content).toBe("重启后接着改"), { timeout: 2000 });

    view.unmount();
    renderApp();

    const again = await screen.findByLabelText("日记正文");
    await waitFor(() => expect(again).toHaveValue("重启后接着改"));
    expect(entry.content).toBe("这是原来的日记。");
  });

  it("saves the edited content and clears the unsaved draft", async () => {
    renderApp();

    const textarea = await screen.findByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "改好了的内容" } });
    fireEvent.click(screen.getByRole("button", { name: "保存修改" }));

    expect(await screen.findByText("已经保存修改。")).toBeInTheDocument();
    expect(await screen.findByText("改好了的内容")).toBeInTheDocument();
    expect(entry.content).toBe("改好了的内容");
    expect(draft).toBeNull();

    const fetchMock = vi.mocked(fetch);
    const patchCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        String(input).endsWith("/api/entries/entry-1") && init?.method === "PATCH",
    );
    expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({
      content: "改好了的内容",
    });
  });

  it("keeps an emptied editor as an unsaved draft", async () => {
    const view = renderApp();

    const textarea = await screen.findByLabelText("日记正文");
    fireEvent.change(textarea, { target: { value: "" } });
    await waitFor(() => expect(draft?.content).toBe(""), { timeout: 2000 });
    expect(entry.content).toBe("这是原来的日记。");

    view.unmount();
    renderApp();

    const again = await screen.findByLabelText("日记正文");
    await waitFor(() => expect(again).toHaveValue(""));
  });
});
