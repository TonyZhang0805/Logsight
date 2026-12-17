import { afterEach, expect, it, vi } from "vitest";
import { api, streamChat } from "./api";

function sseResponse(): Response {
  return new Response('event: status\ndata: {"detail":"x"}\n\n', {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

it("sends source_card_id only when a card suggestion supplies it", async () => {
  const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
    sseResponse(),
  );
  vi.stubGlobal("fetch", fetchMock);

  await streamChat("conversation-1", "suggestion text", false, () => {}, {
    sourceCardId: "card-1",
  });
  await streamChat("conversation-1", "manual input", true, () => {});

  const withSource = JSON.parse(
    String((fetchMock.mock.calls[0][1] as RequestInit).body),
  );
  const withoutSource = JSON.parse(
    String((fetchMock.mock.calls[1][1] as RequestInit).body),
  );
  expect(withSource).toEqual({
    content: "suggestion text",
    allow_web: false,
    source_card_id: "card-1",
  });
  expect(withoutSource).toEqual({ content: "manual input", allow_web: true });
  expect("source_card_id" in withoutSource).toBe(false);
});


it("passes the abort signal and reports when the HTTP response is accepted", async () => {
  const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
    sseResponse(),
  );
  vi.stubGlobal("fetch", fetchMock);
  const controller = new AbortController();
  const accepted = vi.fn();

  await streamChat("conversation-1", "question", false, () => {}, {
    signal: controller.signal,
    onAccepted: accepted,
  });

  const init = fetchMock.mock.calls[0][1] as RequestInit;
  expect(init.signal).toBe(controller.signal);
  expect(accepted).toHaveBeenCalledTimes(1);
});


it("formats validation errors without dumping the submitted input", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      new Response(
        JSON.stringify({
          detail: [
            {
              type: "string_too_long",
              loc: ["body", "content"],
              msg: "String should have at most 4000 characters",
              input: "secret diary text that should never be echoed back",
            },
          ],
        }),
        { status: 422, headers: { "Content-Type": "application/json" } },
      ),
    ),
  );

  await expect(api.createEntry("2026-12-01", "question")).rejects.toMatchObject({
    status: 422,
    message: "String should have at most 4000 characters",
  });
});
