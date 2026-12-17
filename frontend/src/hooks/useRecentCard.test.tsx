import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useRecentCard } from "./useRecentCard";

function Probe() {
  const { status, error } = useRecentCard();
  return (
    <div>
      <span data-testid="status">{status}</span>
      <span data-testid="error">{error}</span>
    </div>
  );
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("stops polling a generating card after ten seconds", async () => {
  vi.useFakeTimers();
  const fetchMock = vi.fn(async () =>
    jsonResponse({ card: null, status: "generating", diary_revision: 1 }),
  );
  vi.stubGlobal("fetch", fetchMock);

  render(<Probe />);
  await act(async () => {
    await Promise.resolve();
  });
  expect(fetchMock.mock.calls.length).toBe(1);

  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500 + 9000);
  });
  const callsAtTenSeconds = fetchMock.mock.calls.length;
  expect(callsAtTenSeconds).toBeGreaterThan(1);

  await act(async () => {
    await vi.advanceTimersByTimeAsync(6000);
  });
  expect(fetchMock.mock.calls.length).toBe(callsAtTenSeconds);
});

it("marks a failed recent-card fetch as failed and reports the error", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("unavailable", { status: 503 })),
  );

  render(<Probe />);

  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("failed"));
  expect(screen.getByTestId("error")).toHaveTextContent("请求失败（503）");
});

it("ignores a late response from an older refresh after focus returned ready", async () => {
  let releaseFirst: (() => void) | null = null;
  let calls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => {
      calls += 1;
      if (calls === 1) {
        await new Promise<void>((resolve) => {
          releaseFirst = resolve;
        });
        return jsonResponse({ card: null, status: "generating", diary_revision: 1 });
      }
      return jsonResponse({ card: null, status: "ready", diary_revision: 2 });
    }),
  );

  render(<Probe />);
  await act(async () => {
    await Promise.resolve();
  });
  expect(calls).toBe(1);

  await act(async () => {
    window.dispatchEvent(new Event("focus"));
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(screen.getByTestId("status")).toHaveTextContent("ready");

  await act(async () => {
    releaseFirst?.();
    await new Promise((resolve) => setTimeout(resolve, 10));
  });

  expect(screen.getByTestId("status")).toHaveTextContent("ready");
});
