import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DraftProvider, useDraft } from "./DraftContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function Probe() {
  const { entryDate, content, clearDraft } = useDraft();
  return (
    <div>
      <span data-testid="probe-date">{entryDate}</span>
      <span data-testid="probe-content">{content}</span>
      <button onClick={() => clearDraft()}>清除测试草稿</button>
    </div>
  );
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("defaults a fresh diary to the nearest date without an entry", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/draft") return jsonResponse(null);
      if (url.pathname === "/api/entries/available-date") {
        return jsonResponse({ date: "2026-12-16" });
      }
      return jsonResponse(null);
    }),
  );

  render(
    <DraftProvider>
      <Probe />
    </DraftProvider>,
  );

  await waitFor(() => expect(screen.getByTestId("probe-date")).toHaveTextContent("2026-12-16"));
});

it("does not replace the date of a dirty draft from storage", async () => {
  window.localStorage.setItem(
    "logsight.draft.v1",
    JSON.stringify({
      entry_date: "2026-12-08",
      content: "已经写了一半的草稿",
      dirty: true,
      savedAt: null,
      updatedAt: null,
    }),
  );
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://localhost");
    if (url.pathname === "/api/draft") return jsonResponse(null);
    if (url.pathname === "/api/entries/available-date") {
      return jsonResponse({ date: "2026-12-16" });
    }
    return jsonResponse(null);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(
    <DraftProvider>
      <Probe />
    </DraftProvider>,
  );

  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(screen.getByTestId("probe-date")).toHaveTextContent("2026-12-08");
  expect(screen.getByTestId("probe-content")).toHaveTextContent("已经写了一半的草稿");
  expect(
    fetchMock.mock.calls.some(([input]) => String(input).endsWith("/available-date")),
  ).toBe(false);
});

it("ignores an older draft GET that resolves after clearDraft", async () => {
  let releaseGet: (() => void) | null = null;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/draft") {
        await new Promise<void>((resolve) => {
          releaseGet = resolve;
        });
        return jsonResponse({
          entry_date: "2026-12-16",
          content: "迟到的旧草稿",
          updated_at: "2026-12-17T10:00:00+00:00",
        });
      }
      if (url.pathname === "/api/entries/available-date") {
        return jsonResponse({ date: "2026-12-15" });
      }
      return jsonResponse(null);
    }),
  );

  render(
    <DraftProvider>
      <Probe />
    </DraftProvider>,
  );
  await waitFor(() => expect(releaseGet).not.toBeNull());

  fireEvent.click(screen.getByRole("button", { name: "清除测试草稿" }));
  expect(screen.getByTestId("probe-content")).toHaveTextContent("");

  await act(async () => {
    releaseGet?.();
    await new Promise((resolve) => setTimeout(resolve, 20));
  });

  expect(screen.getByTestId("probe-content")).toHaveTextContent("");
  expect(screen.getByTestId("probe-date")).not.toHaveTextContent("2026-12-16");
});

it("refreshes the default date after a saved draft is cleared", async () => {
  let availableCalls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/draft") return jsonResponse(null);
      if (url.pathname === "/api/entries/available-date") {
        availableCalls += 1;
        return jsonResponse({ date: availableCalls === 1 ? "2026-12-16" : "2026-12-15" });
      }
      return jsonResponse(null);
    }),
  );

  render(
    <DraftProvider>
      <Probe />
    </DraftProvider>,
  );

  await waitFor(() => expect(screen.getByTestId("probe-date")).toHaveTextContent("2026-12-16"));
  fireEvent.click(screen.getByRole("button", { name: "清除测试草稿" }));

  await waitFor(() => expect(screen.getByTestId("probe-date")).toHaveTextContent("2026-12-15"));
});
