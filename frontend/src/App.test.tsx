import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "./App";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  window.localStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/draft")) return jsonResponse(null);
      if (url.includes("/api/entries/page")) {
        return jsonResponse({ items: [], total: 0, page: 1, page_size: 10 });
      }
      if (url.includes("/api/entries")) return jsonResponse([]);
      return jsonResponse({ items: [], card: null, status: "ready", diary_revision: 0 });
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

it("renders the Logsight shell with recall entry", async () => {
  render(<App />);
  expect(await screen.findByText("Logsight")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "去回忆" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "回忆" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "回顾" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "开始回顾" })).not.toBeInTheDocument();
});
