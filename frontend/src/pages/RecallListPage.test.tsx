import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import RecallListPage from "./RecallListPage";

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

it("shows a recent-card error instead of the first-diary empty state", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/recent-card") {
        return new Response("unavailable", { status: 503 });
      }
      if (url.pathname === "/api/conversations") return jsonResponse({ items: [] });
      return jsonResponse(null);
    }),
  );

  render(
    <MemoryRouter>
      <RecallListPage />
    </MemoryRouter>,
  );

  expect(await screen.findByText(/最近卡加载失败：请求失败（503）/)).toBeInTheDocument();
  expect(screen.queryByText("先写一篇日记，我就在这里等你。")).not.toBeInTheDocument();
});
