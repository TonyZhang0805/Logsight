# Chat Streaming UX Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Keep a streaming reply visible above the sticky composer and stop exposing the evidence-check status in chat.

**Architecture:** Add page-level auto-follow scrolling to ChatPage (follow while near the bottom; never fight a deliberate scroll-up), and remove the draft/checking badges and status event while keeping the deterministic evidence gate and repair loop unchanged. Verify with focused React tests, backend stream-event tests, and a Playwright layout assertion.

**Tech Stack:** React 19 + Vite + TypeScript, Vitest, FastAPI + pytest, Playwright.

**Spec:** [2026-12-17-chat-streaming-ux-design.md](../specs/2026-12-17-chat-streaming-ux-design.md)

## Global Constraints

- Do not change `validate_answer`, `MAX_EVIDENCE_REPAIRS`, prompts, context, time resolution, or DB behavior.
- Never put real diary / conversation / card content or personal identifiers in tests, screenshots, docs, commits, or PR text.
- All changes go through the branch `fix/chat-streaming-ux` → PR → both CI checks green → squash merge into protected `main`.
- The old `Logsight-private-archive` repo is private, archived, and receives no new work.
- User-visible retraction copy is exactly: `刚才那句和日记原文没对上，我重新说。`
- Do not show a "checking"/"核对" label or status in the chat UI.
- The send action, a conversation load, and returning near the bottom re-enable auto-follow; an upward user scroll disables it.

## Review Focus

- **User scrolls up mid-answer:** scrolling must pause without snapping back on the next token, including when a short draft or retract shrinks the document and the browser clamps scrollY to the bottom (that clamp must not re-enable following); actual downward scrolling back near the bottom resumes following.
- **Long answer / many evidence chips:** the final message bottom must remain above the sticky composer after the final reload.
- **Conversation switch:** loading another conversation must start at the bottom and reset a paused follow state.
- **Validation failure:** a retracted draft must clear its text, show only the new natural notice (no checking label), and still end with the repaired answer stored once.
- **No-data / error / empty conversation:** auto-follow must not trigger a scroll loop or break the existing error/empty states.

---

### Task 1: Chat page auto-follow scrolling

**Files:**
- Create: `frontend/src/hooks/useChatAutoScroll.ts`
- Modify: `frontend/src/pages/ChatPage.tsx`
- Test: `frontend/src/pages/ChatPage.scroll.test.tsx`

**Interfaces:**
- `useChatAutoScroll(conversationId: string | undefined, loading: boolean, updates: readonly unknown[]): () => void`
  - Listens to window scroll; tracks whether the page is within 120px of the bottom.
  - Uses `useLayoutEffect` to set the scrolling element's `scrollTop` to `scrollHeight` when `loading` is false, following is active, and an update occurred.
  - Resets following to true whenever `conversationId` changes.
  - Returns a stable `followNow()` callback used by `send()` to re-enable following after the user has scrolled up.
- ChatPage calls `const followNow = useChatAutoScroll(id, loading, [messages, streaming, streamingText, statusText, draftNotice, error])` and calls `followNow()` when a new send starts.

- [x] **Step 1: Write failing ChatPage scroll tests**

Create `frontend/src/pages/ChatPage.scroll.test.tsx` with a fetch mock for `/api/meta`, `/api/recent-card`, the conversation detail, and a controllable SSE POST response. Stub `window.innerHeight = 800`, `window.scrollY`, `document.documentElement.scrollHeight = 3000`, and `document.documentElement.scrollTop = 0` before each test. Assert:

```ts
// after conversation load
expect(document.documentElement.scrollTop).toBe(3000);

// while streaming, after a token makes the page taller
expect(document.documentElement.scrollTop).toBe(3000);

// after a user scroll event while scrollY = 0 (not near bottom)
expect(document.documentElement.scrollTop).toBe(0); // the next token must not yank it back

// after scrollY = 2200 and a scroll event, then a token
expect(document.documentElement.scrollTop).toBe(3000);

// after user scrolls to top, a new send re-enables following
expect(document.documentElement.scrollTop).toBe(3000);
```

- [x] **Step 2: Run the new test and confirm it fails**

Run: `cd frontend && npx vitest run src/pages/ChatPage.scroll.test.tsx`  
Expected: FAIL because loading/sending/tokens do not scroll the page.

- [x] **Step 3: Implement `useChatAutoScroll` and wire it into ChatPage**

Add `frontend/src/hooks/useChatAutoScroll.ts` with the interface above. Use:

```ts
const NEAR_BOTTOM_PX = 120;
const atBottom = () =>
  window.innerHeight + window.scrollY >=
  document.documentElement.scrollHeight - NEAR_BOTTOM_PX;
const scrollRoot = document.scrollingElement ?? document.documentElement;
```

Register a passive `scroll` listener that sets the follow ref to `atBottom()`. In the layout effect, guard on `!loading && followRef.current` and assign `scrollRoot.scrollTop = document.documentElement.scrollHeight`. Reset the ref on `conversationId` change. Return a stable callback that sets the ref to true.

In `ChatPage`, install the hook after state declarations and call `followNow()` at the top of `send()`.

- [x] **Step 4: Run the focused tests**

Run: `cd frontend && npx vitest run src/pages/ChatPage.scroll.test.tsx src/pages/ChatPage.test.tsx src/pages/ChatPageIdSwitch.test.tsx`  
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add frontend/src/hooks/useChatAutoScroll.ts frontend/src/pages/ChatPage.tsx frontend/src/pages/ChatPage.scroll.test.tsx
git commit -m "fix(web): follow chat stream above composer"
```

---

### Task 2: Hide the visible evidence-check state

**Files:**
- Modify: `frontend/src/pages/ChatPage.tsx`
- Modify: `frontend/src/components/MessageList.tsx`
- Modify: `frontend/src/styles.css`
- Modify: `backend/app/chat/pipeline.py`
- Test: `frontend/src/components/MessageList.test.tsx`
- Test: `backend/tests/test_chat_pipeline.py`

**Interfaces:**
- MessageList no longer accepts `drafting` and renders no `草稿 · 核对中` badge.
- ChatPage no longer keeps a `drafting` state; it uses `draft` events only to clear a stale retract notice and uses the new fallback retract message.
- Backend pipeline stops emitting the `status` event with stage `checking`; it still calls `validate_answer`, logs reasons, retracts, repairs, and stores exactly one assistant message.
- Backend `_retract` and Frontend fallback text both use `刚才那句和日记原文没对上，我重新说。`

- [x] **Step 1: Write/update failing UI and backend tests**

In `MessageList.test.tsx`, update all calls to omit `drafting`, replace the draft-label test with:

```ts
expect(screen.getByText("这是一句草稿")).toBeInTheDocument();
expect(screen.queryByText("草稿 · 核对中")).not.toBeInTheDocument();
```

and assert the retraction notice uses `刚才那句和日记原文没对上，我重新说。` without any `核对` text.

In `backend/tests/test_chat_pipeline.py`, assert in the streaming answer test:

```py
assert "checking" not in collector.stages()
```

and in the invalid-draft test assert the retract payload equals the new copy and that only one assistant message is stored.

- [x] **Step 2: Run tests and confirm failure**

Run: `cd frontend && npx vitest run src/components/MessageList.test.tsx`  
Run: `cd backend && uv run pytest -q tests/test_chat_pipeline.py -k streaming`  
Expected: FAIL because the badge/status still exists and the copy/event contract is old.

- [x] **Step 3: Implement the UI and event cleanup**

- Remove the `drafting` prop/state; keep the `draft` event only to clear the old retract notice; remove the `draft-badge` JSX and its CSS (including the badge-only reduced-motion rule).
- In ChatPage `retract`, keep `setStreamingText("")`, remove the drafting state call, update the fallback string.
- Remove `await emit(_status_event("checking", "我在核对这句话"))` from `pipeline.py`; update `_retract` string.
- Keep `logger.info` evidence-rejection logs and the repair loop unchanged.

- [x] **Step 4: Run focused tests**

Run: `cd frontend && npx vitest run src/components/MessageList.test.tsx src/pages/ChatPage.test.tsx src/pages/ChatPageIdSwitch.test.tsx src/pages/ChatPage.scroll.test.tsx`  
Run: `cd backend && uv run pytest -q tests/test_chat_pipeline.py`  
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add frontend/src/pages/ChatPage.tsx frontend/src/components/MessageList.tsx frontend/src/styles.css frontend/src/components/MessageList.test.tsx backend/app/chat/pipeline.py backend/tests/test_chat_pipeline.py
git commit -m "fix(chat): hide evidence check status from stream"
```

---

### Task 3: Layout E2E, documentation, and verification

**Files:**
- Modify: `frontend/e2e/recall.spec.ts`
- Modify: `docs/PRD.md`
- Modify: `docs/superpowers/specs/2026-12-07-chat-recall-design.md`
- Modify: `AGENTS.md` (and add the new spec/plan links)

- [x] **Step 1: Add the E2E geometry assertion**

After `相关日记` is visible in `frontend/e2e/recall.spec.ts`, poll:

```ts
const aboveComposer = await page.evaluate(() => {
  const messages = [...document.querySelectorAll(".message-list .message")];
  const last = messages[messages.length - 1]?.getBoundingClientRect();
  const composer = document.querySelector(".composer")?.getBoundingClientRect();
  return Boolean(last && composer && last.bottom <= composer.top + 1 && composer.top < window.innerHeight);
});
expect(aboveComposer).toBe(true);
```

- [x] **Step 2: Update the normative docs**

Update `docs/PRD.md` FR-4 with the auto-follow rule, no visible `checking` label, and the exact retraction copy. Update the 2026-12-07 chat design bullets/event sequence to point at the new 2026-12-17 design. Add a concise 2026-12-17 streaming-UX line to the current-stage section of `AGENTS.md` (and any test counts after verification). Do not change any prompt/eval contracts.

- [x] **Step 3: Run the full verification suite**

Run, in order:
```bash
cd backend && uv run ruff check . && uv run pytest -q
cd frontend && npm run typecheck && npm run test && npm run build
cd frontend && npm run e2e
```
Expected: ruff clean; backend and frontend/Vitest green; build green; E2E 6 passing (modulo any pre-existing environment blocker, report honestly).

- [x] **Step 4: Review the branch diff and privacy gate**

Run `git diff main...HEAD --stat`, inspect the complete diff for accidental private content, and confirm only intended files changed. Ensure no `data/local`, DB, real diary content, or generated artifacts are staged.

- [x] **Step 5: Commit docs/tests and open the PR**

```bash
git add frontend/e2e/recall.spec.ts docs/PRD.md docs/superpowers/specs/2026-12-07-chat-recall-design.md AGENTS.md docs/superpowers/specs/2026-12-17-chat-streaming-ux-design.md docs/superpowers/plans/2026-12-17-chat-streaming-ux.md
git commit -m "docs: record chat streaming UX behavior"
git push -u origin fix/chat-streaming-ux
gh pr create --base main --head fix/chat-streaming-ux --title "fix(chat): keep streaming above composer and hide check status" --body "## What\n...\n## Why\n...\n## How verified\n...\n"
```

Use the PR template content: what, why, actual commands/results, risk/rollback. Do not claim tests you did not run. Wait for CI (`gh pr checks`), then squash-merge with branch deletion once both required checks are green. Sync local `main` afterwards.
