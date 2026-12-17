# Logsight v2 对话式回忆 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace Logsight's five-dimension review report with a diary-grounded, warm, multi-conversation recall chat: a global recent card, time-range resolution, evidence links, optional Zhipu web search, and an offline evaluation harness.

**Architecture:** FastAPI + SQLite backend with deterministic time resolution, budgeted full/compact diary context, a bounded JSON tool loop (web search / entry drill-down), a deterministic evidence gate, and SSE. React 19 chat UI with a global recent card, evidence drawer, and no cross-conversation memory.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2, SQLite/FTS5, httpx, OpenAI-compatible DeepSeek; React 19, Vite, TypeScript, React Router, Vitest, Playwright; Zhipu Web Search API.

**Spec:** `docs/superpowers/specs/2026-12-07-chat-recall-design.md`

**PRD:** `docs/PRD.md`

**Status:** Approved; core implementation on `feat/chat-recall`; live Test 30 failed once (metric/label issues); post-fix 10-case holdout L1 green; original Test not rerun; author review / PR pending.

## Global Constraints

- Single user, local-only Web app; bind `127.0.0.1`; no auth, no public demo, no mobile app.
- Diary is the only evidence. Conversations are independent; never read or cite another conversation.
- No fixed dimensions, review report, diff, feedback buttons, `/reviews`, `/insights`, `/ask`.
- Recent card is global and live: one card per `diary_revision`; new conversations reuse it; every conversation shows the current card; never generate on conversation creation.
- Time policy C: explicit / relative / anchor / ambiguous; use `entry_date`, `Asia/Hong_Kong`; answer must state `used_ranges`; no out-of-range citations.
- Evidence gate: `entry_id` must be in `seen_ids` and range union; quote must be exact substring ≥6 normalized Chinese chars; `recall` needs ≥1; max 6.
- Web search: Zhipu `POST https://open.bigmodel.cn/api/paas/v4/web_search`, `search_std`, `search_intent=false`, query ≤70 chars; never send diary text / names / dates; snippets only; no full-page fetch.
- Keys only in `.env.local` (gitignored, 600); never print / commit / send; Zhipu via `make zhipu-key`, verify `make zhipu-check`.
- Tone: second person, 2–5 short paragraphs, 120–350 chars typical; no headings / bullets unless asked; no diagnosis, therapy, moralizing, future prediction, dependency.
- No cross-conversation memory; user says "上次我们聊的" → admit the limit; do not invent.
- Tests never call live APIs; CI uses mock engine + mock web. Live eval only local with author, keys, and explicit cost.
- `make lint`, `make test`, `make web-typecheck`, `make web-test`, `make web-build`, `make e2e` must pass; conventional commits; PR per `docs/PR_GUIDE.md`.

## Review Focus

1. **Cross-conversation claim** — a new conversation asked "上次我们聊的" must not invent a past chat; it should say conversations are independent and reconnect through the diary. Owning tests: Task 9 pipeline prompt/answer, Task 14 case.
2. **Edited / deleted evidence** — an answer cites an entry that is later edited or deleted; the UI must show "后来被修改 / 已删除" with the original quote, not a broken claim. Owning tests: Task 10 serialization, Task 12 drawer.
3. **Ambiguous / no-data time** — question has no time cue or points outside coverage; the answer must state a range and either use it or warmly refuse, never silently read everything or invent a date. Owning tests: Task 4, Task 9, Task 14.
4. **Card update fan-out** — a diary update while multiple conversations exist; all conversations show the current card, new conversations do not regenerate it, and no duplicate card is created for one revision. Owning tests: Task 8, Task 11, Task 12.
5. **Web query leak / degradation** — a web-worthy question contains a name or diary phrase; the query must be blocked/rewritten, and no key / no result must degrade to diary-only. Owning tests: Task 7, Task 9, Task 14.

## File Structure

```
backend/app/
  models.py                      # + DiaryMeta, Conversation, Message, RecentCard
  api/
    conversations.py             # new: CRUD + SSE messages
    recent_card.py               # new: current card + status
    entries.py                   # modify: revision bump, card background hook
    system.py                    # modify: meta / export / delete
  services/
    diary.py                     # new: revision, coverage, recent entries
    web_search.py                # new: Zhipu provider + null + guard
  chat/
    __init__.py
    schemas.py                   # new: ranges, actions, answers, events, reads
    time_range.py                # new: resolver
    retrieval.py                 # new: range/FTS/get entry
    context.py                   # new: full/compact context
    evidence.py                  # new: deterministic gate
    prompts.py                   # new: persona / time / card prompts
    pipeline.py                  # new: orchestration + SSE events
  cards/
    __init__.py
    generator.py                 # new: recent card generation/validation
    prompts.py                   # new: card system/user prompt
  core/config.py                 # modify: Zhipu + chat budgets
backend/tests/
  test_chat_models.py
  test_diary_revision.py
  test_chat_schemas.py
  test_time_range.py
  test_context.py
  test_chat_evidence.py
  test_web_search.py
  test_recent_card.py
  test_chat_pipeline.py
  test_conversations_api.py
  test_system_v2.py
frontend/src/
  api.ts                         # modify: new types + stream parser
  App.tsx                        # modify: /recall, /recall/:id, /entries/:id
  pages/
    RecallListPage.tsx           # new
    ChatPage.tsx                 # new
    EntryPage.tsx                # new
    JournalPage.tsx              # modify: remove review CTA, add recall toast
    SettingsPage.tsx             # modify: web search / privacy
  components/
    RecentCard.tsx               # new
    MessageList.tsx              # new
    Composer.tsx                 # new
    EvidenceChips.tsx            # new
    EntryDrawer.tsx              # new
  hooks/
    useChatStream.ts             # new
    useRecentCard.ts             # new
frontend/e2e/
  recall.spec.ts                 # new
eval/
  chat_cases/                    # new: 30 synthetic + 6 card + local-only template
  chat_run.py
  chat_metrics.py
  chat_judge.py
  test_chat_metrics.py
```

## Pre-flight (not a task)

Do this before Task 1. It assumes the approved design default (§11.5): merge draft PR #4 as the v1.1 baseline, then build v2 on a fresh branch. If 作者 chooses to close #4 instead, replace the merge with a close and cherry-pick the live-engine/telemetry commits.

```bash
git stash push -u -m "v2 design + zhipu config"
gh pr ready 4
gh pr merge 4 --squash --delete-branch
git checkout main
git pull --ff-only
git checkout -b feat/chat-recall
git stash pop
# If stash pop conflicts (PR #4 touched README/AGENTS), keep the v2 design/config
# side of the conflict, then continue; .env.local is ignored and unaffected.
git add docs/superpowers/specs/2026-12-07-chat-recall-design.md docs/superpowers/plans/2026-12-07-chat-recall-v2.md docs/PRD.md scripts .env.example Makefile README.md AGENTS.md
git commit -m "docs: approve v2 chat recall design, PRD, and plan"
make test
```

- `.env.local` is ignored and is not stashed; the Zhipu key stays local.
- If `make test` fails on `main` before any v2 change, stop and report; do not build on a red baseline.

---

### Task 1: Chat tables and migration

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/app/alembic/versions/<new>_chat_tables.py`
- Test: `backend/tests/test_chat_models.py`

**Interfaces:**
- `class DiaryMeta(Base)`: `id: int` PK default 1; `revision: int` default 0; `generating_revision: int | None`; `updated_at: datetime`.
- `class Conversation(Base)`: `id: str` PK; `title: str` default `"新回忆"`; `created_at`, `updated_at`; `last_message_at: datetime | None`; `message_count: int` default 0; `messages` relationship cascade.
- `class Message(Base)`: `id`, `conversation_id` FK `conversations.id` cascade; `role` (`user`/`assistant`); `content`; `status` default `"complete"`; `answer_type: str | None`; `evidence_json: list` default `[]`; `used_ranges_json: list` default `[]`; `web_sources_json: list` default `[]`; `card_id: str | None`; `tool_calls`, `prompt_tokens`, `completion_tokens`, `cost_usd` default 0; `error: str | None`; `created_at`.
- `class RecentCard(Base)`: `id`, `diary_revision` unique, `observation`, `suggestions_json`, `evidence_json`, `range_json`, `status`, `model`, `prompt_version`, `created_at`.

- [ ] **Step 1: Write failing model tests**

```python
def test_conversation_message_cascade(db):
    conv = Conversation(title="t")
    db.add(conv); db.commit(); db.refresh(conv)
    msg = Message(conversation_id=conv.id, role="user", content="hi")
    db.add(msg); db.commit(); db.refresh(msg)
    db.delete(conv); db.commit()
    assert db.get(Message, msg.id) is None

def test_diary_meta_singleton_and_card_revision_unique(db):
    db.add(DiaryMeta(id=1, revision=0)); db.commit()
    db.add(RecentCard(diary_revision=1, observation="x", suggestions_json=[], evidence_json=[], range_json={}))
    db.commit()
    with pytest.raises(IntegrityError):
        db.add(RecentCard(diary_revision=1, observation="y", suggestions_json=[], evidence_json=[], range_json={}))
        db.commit()
    db.rollback()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_chat_models.py -q`
Expected: FAIL with `ImportError` / missing table.

- [ ] **Step 3: Add the four models and migration**

Implement fields exactly as listed; add `UniqueConstraint("diary_revision", name="uq_recent_card_revision")` on `RecentCard`; add `ondelete="CASCADE"` on `Message.conversation_id`. Generate the migration with `uv run alembic revision -m "chat tables"` and write `upgrade()` creating `diary_meta`, `conversations`, `messages`, `recent_cards` with matching types/indexes/FK. Do not drop old tables.

- [ ] **Step 4: Run tests and migration**

Run: `cd backend && uv run pytest tests/test_chat_models.py -q`
Expected: PASS.
Run: `cd backend && DB_PATH=/tmp/logsight-v2-migrate.db uv run alembic upgrade head && DB_PATH=/tmp/logsight-v2-migrate.db uv run python -c "import sqlite3; print(sorted(r[0] for r in sqlite3.connect('/tmp/logsight-v2-migrate.db').execute(\"select name from sqlite_master where type='table'\")))"`
Expected: includes `diary_meta`, `conversations`, `messages`, `recent_cards`.

- [ ] **Step 5: Commit**

```bash
git add backend/app/models.py backend/alembic/versions backend/tests/test_chat_models.py
git commit -m "feat(chat): add conversation, message, card, and diary meta tables"
```

---

### Task 2: Diary revision and coverage

**Files:**
- Create: `backend/app/services/diary.py`
- Modify: `backend/app/api/entries.py`
- Test: `backend/tests/test_diary_revision.py`

**Interfaces:**
- `@dataclass(frozen=True) class DiaryCoverage`: `first_date: date | None`, `last_date: date | None`, `count: int`, `month_counts: dict[str, int]`; method `prompt_text(self) -> str`.
- `get_or_create_meta(db: Session) -> DiaryMeta`
- `get_revision(db: Session) -> int`
- `bump_revision(db: Session) -> int`
- `get_coverage(db: Session) -> DiaryCoverage`
- `recent_entries(db: Session, days: int = 30, now: datetime | None = None) -> list[Entry]`

- [ ] **Step 1: Write failing revision tests**

```python
def test_create_update_delete_bump_revision(client, db):
    first = client.post("/api/entries", json={"entry_date": "2026-06-01", "content": "今天开始实习。"}).json()
    db.expire_all()
    assert get_revision(db) == 1
    assert client.patch(f"/api/entries/{first['id']}", json={"content": "今天开始实习，很紧张。"}).status_code == 200
    db.expire_all()
    assert get_revision(db) == 2
    assert client.delete(f"/api/entries/{first['id']}").status_code == 204
    db.expire_all()
    assert get_revision(db) == 3

def test_failed_duplicate_does_not_bump(client, db):
    payload = {"entry_date": "2026-06-01", "content": "a"}
    assert client.post("/api/entries", json=payload).status_code == 201
    assert client.post("/api/entries", json=payload).status_code == 409
    db.expire_all()
    assert get_revision(db) == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_diary_revision.py -q`
Expected: FAIL with `ImportError: app.services.diary`.

- [ ] **Step 3: Implement diary service and wire entry mutations**

`bump_revision` calls `get_or_create_meta`, increments, sets `updated_at=utcnow()`, `db.flush()`, returns. Call it in `create_entry` (after `db.add`, before commit), `update_entry`, `delete_entry`; do not bump on the 409 duplicate path. `get_coverage` loads `entry_date` values ordered; `month_counts` keyed `YYYY-MM`. `recent_entries` filters `entry_date >= (now or utcnow()).date() - timedelta(days=days)` and orders ascending.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_diary_revision.py tests/test_entries.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/diary.py backend/app/api/entries.py backend/tests/test_diary_revision.py
git commit -m "feat(diary): bump revision and expose coverage"
```

---

### Task 3: Chat schemas and engine methods

**Files:**
- Create: `backend/app/chat/__init__.py`, `backend/app/chat/schemas.py`
- Modify: `backend/app/engine.py`, `backend/app/core/config.py`
- Test: `backend/tests/test_chat_schemas.py`

**Interfaces:**
- `TimeRange(start: date, end: date, label: str, role: Literal["primary","comparison","context"]="primary")`; validator swaps reversed dates.
- `ResolvedTime(ranges: list[TimeRange], question_type: str, confidence: Literal["high","medium","low"], clarify: str | None = None, reason: str = "")`.
- `TimeResolutionDraft` (same range fields; no reason required).
- `ChatEvidenceDraft(entry_id: str, quote: str, note: str | None = None)`.
- `ChatAnswerDraft(answer_type: Literal["recall","clarify","refusal","support"] = "recall", answer: str = "", evidence: list[ChatEvidenceDraft] = [], used_ranges: list[TimeRange] = [], limitations: str | None = None, web_query: str | None = None, web_urls: list[str] = [])`; normalize singular `used_range` to `used_ranges`.
- `ChatAction(ChatAnswerDraft)`: adds `action: Literal["tool","answer"]`, `tool: str | None`, `arguments: dict`; normalize `action in {"search_entries","get_entry","web_search"}` into tool, `used_range` → `used_ranges`.
- `CardDraft(observation: str, suggestions: list[str], evidence: list[ChatEvidenceDraft])`.
- `ChatEvidence(entry_id, entry_date, quote, note, entry_updated_at, content_hash)`; `ChatAnswer(answer_type, answer, evidence, used_ranges, limitations, web_sources)`; `WebSource(title,url,snippet,domain,published_date)`.
- `ChatEvent(event: Literal["status","ranges","draft","token","replace","retract","evidence","web_sources","done","error"], data: dict)`.
- `ChatResult(message_id: str, conversation_id: str, answer: ChatAnswer)`.
- Read models: `ConversationRead(id,title,created_at,updated_at,message_count)`, `MessageRead(id,role,content,status,answer_type,evidence,used_ranges,web_sources,created_at)`, `RecentCardRead(id,diary_revision,observation,suggestions,evidence,range,status,created_at)`; evidence in reads adds `entry_exists: bool` / `entry_changed: bool` at serialization time.
- `ReviewEngine` protocol gains: `resolve_time(question, coverage, previous) -> TimeResolutionDraft`, `chat_step(messages) -> ChatAction`, `card(prompt) -> CardDraft`.
- `DeepSeekEngine` implements them with `_json` / a new `_json_messages`; `MockEngine` implements deterministic versions.

- [ ] **Step 1: Write failing schema tests**

```python
def test_chat_action_normalizes_tool_and_singular_range():
    action = ChatAction.model_validate({"action": "search_entries", "arguments": {"query": "六月"}})
    assert action.action == "tool" and action.tool == "search_entries"
    action2 = ChatAction.model_validate({"action": "answer", "answer": "x", "used_range": {"start": "2026-06-01", "end": "2026-06-30", "label": "六月"}})
    assert action2.used_ranges[0].start.isoformat() == "2026-06-01"

def test_time_range_swaps_reversed_dates():
    r = TimeRange(start=date(2026, 6, 30), end=date(2026, 6, 1), label="六月")
    assert r.start < r.end
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_chat_schemas.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement schemas and engine methods**

Add config fields: `zhipu_api_key: str | None = None`, `web_search_provider: str = "zhipu"`, `zhipu_search_engine: str = "search_std"`, `zhipu_search_intent: bool = False`, `zhipu_search_count: int = 5`, `zhipu_search_content_size: str = "medium"`, `zhipu_search_recency: str = "noLimit"`, `chat_context_budget_tokens: int = 48000`. `DeepSeekEngine._json_messages` calls the client with a messages list, `response_format={"type":"json_object"}`, records usage, validates schema, retries once with a schema correction. `chat_step` uses `_json_messages(ChatAction, messages, agent_model, 0.3)`. `resolve_time` and `card` use `_json`. `MockEngine.chat_step` parses `[entry_id] YYYY-MM-DD` blocks from the last user message, returns a `ChatAction` with one or two real evidence quotes; `MockEngine.resolve_time` returns a broad draft; `MockEngine.card` returns a generic draft (generator may fall back).

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_chat_schemas.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/chat/__init__.py backend/app/chat/schemas.py backend/app/engine.py backend/app/core/config.py backend/tests/test_chat_schemas.py
git commit -m "feat(chat): define chat schemas and engine adapter methods"
```

---

### Task 4: Time-range resolver

**Files:**
- Create: `backend/app/chat/time_range.py`
- Test: `backend/tests/test_time_range.py`

**Interfaces:**
- `parse_explicit_ranges(question: str, now: datetime) -> list[TimeRange] | None`
- `default_resolution(question: str, now: datetime, coverage: DiaryCoverage) -> ResolvedTime`
- `shift_previous(question: str, previous: list[TimeRange], coverage: DiaryCoverage, now: datetime) -> ResolvedTime | None`
- `async def resolve_time(question, coverage, previous_ranges, engine, now=None) -> ResolvedTime`

- [ ] **Step 1: Write failing resolver tests**

```python
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
COV = DiaryCoverage(date(2026, 6, 1), date(2026, 12, 3), 121, {"2026-06": 20, "2026-12": 3})

def test_explicit_june_and_two_ranges():
    r = parse_explicit_ranges("六月我在干嘛？", NOW)
    assert r[0].start.isoformat() == "2026-06-01" and r[0].end.isoformat() == "2026-06-30"
    r2 = parse_explicit_ranges("六月和九月比，我有什么变化？", NOW)
    assert len(r2) == 2 and r2[1].start.month == 9

def test_default_mood_is_14_days_vs_previous_14():
    r = default_resolution("我最近心情怎么样？", NOW, COV)
    assert r.ranges[0].start == date(2026, 11, 23)
    assert r.ranges[1].role == "comparison"

@pytest.mark.asyncio
async def test_anchor_uses_engine_fallback():
    engine = FakeTimeEngine()
    r = await resolve_time("刚来新城市那会儿", COV, None, engine, NOW)
    assert engine.calls == 1 and r.ranges
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_time_range.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement rules + engine fallback**

Parse `YYYY-MM-DD`, `YYYY年M月`, `M月`, `上个月`, `这周`, `上周`, `今天`, `昨天`, `最近N天`, `过去N个月`, `从X到Y`; use `Asia/Hong_Kong` for calendar boundaries. Defaults exactly as design §4.5.2: fact = coverage; growth = 90 days vs previous 90; mood = 14 days vs previous 14 (widen to 30 if <3 entries); achievement/failure = 90 days; ambiguous = 90 days. Call the engine only for anchor/ambiguous (`刚来`, `开学`, `实习`, `答辩`, `分手`, `搬`, `第一次`, or no keyword match); validate returned ranges (≤3, start≤end); fallback to default on error. `shift_previous` handles `那后来呢` / `再往前` / `那段时间`, shifting only `primary`.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_time_range.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/chat/time_range.py backend/tests/test_time_range.py
git commit -m "feat(chat): resolve explicit, relative, anchor, and follow-up ranges"
```

---

### Task 5: Retrieval and budgeted context

**Files:**
- Create: `backend/app/chat/retrieval.py`, `backend/app/chat/context.py`
- Test: `backend/tests/test_context.py`

**Interfaces:**
- `entries_in_ranges(db, ranges) -> list[Entry]`
- `search_entries(db, query, ranges=None, limit=5) -> list[Entry]`
- `get_entry(db, entry_id) -> Entry | None`
- `@dataclass class BuiltContext`: `text: str`, `entries: list[Entry]`, `seen_ids: set[str]`, `mode: Literal["full","compact"]`, `token_estimate: int`
- `count_tokens(text: str) -> int` (ceil(len/1.6))
- `build_context(db, ranges, question, history, card, budget_tokens=48000) -> BuiltContext`

- [ ] **Step 1: Write failing context tests**

```python
def test_full_context_includes_all_range_entries_and_excludes_outside(db):
    ctx = build_context(db, [TimeRange(date(2026,6,1), date(2026,6,30), "六月")], "六月", [], None, 48000)
    assert ctx.mode == "full"
    assert ctx.seen_ids == {e.id for e in june_entries}
    assert "2026-07" not in ctx.text

def test_compact_digest_is_not_evidence_until_fetched(db):
    ctx = build_context(db, [JuneRange], "六月", [], None, budget_tokens=1)
    assert ctx.mode == "compact"
    digest_id = first_digest_id(ctx.text)
    assert digest_id not in ctx.seen_ids
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_context.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement retrieval and context**

Reuse the FTS query shape from `api/entries.py`; on FTS error fall back to `content.contains`. Full mode renders `[id] YYYY-MM-DD\ncontent` for every range entry, coverage, current card (marked "只是提示，不是日记证据"), and last 20 history messages / 8k tokens. Compact mode renders monthly counts, up to 6 representative entries per month (FTS hits first, then recent, then evenly spaced) as date + first 80 chars, plus FTS top 8 full entries; only the full entries and tool results go in `seen_ids`; digest IDs do not. Truncate to fit `budget_tokens`.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_context.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/chat/retrieval.py backend/app/chat/context.py backend/tests/test_context.py
git commit -m "feat(chat): build budgeted full and compact diary context"
```

---

### Task 6: Evidence gate

**Files:**
- Create: `backend/app/chat/evidence.py`
- Test: `backend/tests/test_chat_evidence.py`

**Interfaces:**
- `class EvidenceError(ValueError)`: `.reason: str`.
- `validate_answer(draft: ChatAnswerDraft, entries_by_id: dict[str, Entry], seen_ids: set[str], ranges: list[TimeRange], now: datetime) -> ChatAnswer`
- `fallback_answer(ranges: list[TimeRange]) -> ChatAnswer`
- `repair_message(reason: str) -> str`

- [ ] **Step 1: Write failing gate tests**

```python
def test_recall_without_evidence_is_rejected(entries):
    with pytest.raises(EvidenceError) as exc:
        validate_answer(ChatAnswerDraft(answer_type="recall", answer="你最近很好", evidence=[]), entries, set(entries), [range], NOW)
    assert exc.value.reason == "no_evidence"

def test_quote_must_be_exact_and_at_least_six_chars(entries):
    with pytest.raises(EvidenceError):
        validate_answer(draft_with(quote="今天"), ...)
    with pytest.raises(EvidenceError):
        validate_answer(draft_with(quote="编造的一句话"), ...)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_chat_evidence.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement validation**

Normalize whitespace; require exact substring (no fuzzy repair); min 6 normalized chars; max 6 evidence; entry in `seen_ids`, DB, and range union; fill `entry_date`, `entry_updated_at`, `content_hash`; `recall` ≥1; `clarify` / `refusal` / `support` allow 0. `fallback_answer` returns `answer_type="refusal"` with the warm "没有找到足够的细节，不想替你编" text and no evidence. `repair_message` names the exact failure (missing id / quote / range / too many) and asks for a corrected JSON.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_chat_evidence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/chat/evidence.py backend/tests/test_chat_evidence.py
git commit -m "feat(chat): enforce exact diary evidence in answers"
```

---

### Task 7: Zhipu web search provider and query guard

**Files:**
- Create: `backend/app/services/web_search.py`
- Test: `backend/tests/test_web_search.py`

**Interfaces:**
- `@dataclass(frozen=True) class WebResult`: `title`, `url`, `snippet`, `domain`, `published_date: str | None = None`.
- `class WebSearchProvider(Protocol)`: `async def search(query, max_results=5, recency="noLimit") -> list[WebResult]`.
- `class ZhipuProvider`: `__init__(api_key, engine="search_std", base_url=..., timeout=15, client: httpx.AsyncClient | None = None)`; `async search`.
- `class NullProvider`; `class WebSearchError(Exception)`.
- `get_web_search_provider(settings) -> WebSearchProvider`.
- `query_leaks_diary(query: str, entries: list[Entry]) -> bool` (8-char normalized n-gram; query <8 → False).

- [ ] **Step 1: Write failing web tests**

```python
@pytest.mark.asyncio
async def test_zhipu_request_and_mapping():
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"search_result": [{
            "title": "示例城市天气", "link": "https://example.com/weather",
            "content": "今天多云。", "media": "example.com",
            "publish_date": "2026-12-06",
        }]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = ZhipuProvider("fake.key", client=client)
    results = await provider.search("示例城市 天气", 3)
    assert results[0].url == "https://example.com/weather"
    assert captured["body"]["search_engine"] == "search_std"
    assert captured["body"]["search_intent"] is False

def test_diary_ngram_is_blocked():
    entry = Entry(content="今天在示例大学附近找房子，走了很久。")
    assert query_leaks_diary("示例大学附近找房子", [entry]) is True
    assert query_leaks_diary("示例城市 天气", [entry]) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_web_search.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement provider + guard**

POST to `https://open.bigmodel.cn/api/paas/v4/web_search` with `Authorization: Bearer <key>`, `search_query`, `search_engine`, `search_intent=False`, `count`, `content_size="medium"`, `search_recency_filter`, `request_id="logsight-web-search"`. Map `title/link/content/media/publish_date`; truncate snippet to 300; raise `WebSearchError` on HTTP / 1701 / 1702 / 1703 / query >70. `get_web_search_provider` returns `NullProvider` if `settings.web_search_provider != "zhipu"` or no key. `query_leaks_diary` normalizes whitespace and checks every 8-char window of the query against diary content.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_web_search.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/web_search.py backend/tests/test_web_search.py
git commit -m "feat(web): add zhipu search provider and diary leak guard"
```

---

### Task 8: Recent card generator and API

**Files:**
- Create: `backend/app/cards/__init__.py`, `backend/app/cards/generator.py`, `backend/app/cards/prompts.py`, `backend/app/api/recent_card.py`
- Modify: `backend/app/api/entries.py`, `backend/app/main.py`
- Test: `backend/tests/test_recent_card.py`

**Interfaces:**
- `build_card_prompt(changed_entries: list[Entry], recent_entries: list[Entry], previous_card: RecentCard | None) -> str`
- `class CardGenerator`: `__init__(session_factory, engine, now_fn=...)`; `async def ensure_current() -> RecentCard | None`; `async def generate(revision: int | None = None) -> RecentCard | None`.
- `validate_card(draft: CardDraft, entries_by_id: dict[str, Entry]) -> CardDraft`
- `serialize_card(db, card: RecentCard) -> RecentCardRead`
- `GET /api/recent-card -> {"card": RecentCardRead | None, "status": "ready"|"generating"|"failed", "diary_revision": int}`
- `refresh_recent_card(revision: int | None = None) -> None` (module function used by BackgroundTasks).

- [ ] **Step 1: Write failing card tests**

```python
def test_card_reused_for_same_revision(db_factory, fake_card_engine, story):
    gen = CardGenerator(db_factory, fake_card_engine)
    first = asyncio.run(gen.ensure_current())
    second = asyncio.run(gen.ensure_current())
    assert first.id == second.id
    assert fake_card_engine.card_calls == 1

def test_card_regenerates_on_new_revision(db_factory, fake_card_engine, story, db):
    gen = CardGenerator(db_factory, fake_card_engine)
    asyncio.run(gen.generate(1))
    bump_revision(db)
    db.commit()
    card = asyncio.run(gen.generate(2))
    assert card.diary_revision == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_recent_card.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement generator, hook, and API**

`generate` reads the current revision, returns existing card if its revision matches, sets `DiaryMeta.generating_revision`, loads `recent_entries(30)` plus entries with `updated_at > previous_card.created_at` (or latest 5 on first run), calls `engine.card(prompt)`, validates 1–3 exact-quote evidence / 2–3 suggestions / non-empty observation, falls back to the latest entry with a gentle template, inserts one card, resets `generating_revision`, and commits. `GET /api/recent-card` returns the latest card + `generating` status; when stale and not generating, schedules `refresh_recent_card` via `BackgroundTasks` and returns the old card. In `api/entries.py`, add `background_tasks: BackgroundTasks` and `background_tasks.add_task(refresh_recent_card, revision)` after create/update/delete.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_recent_card.py tests/test_entries.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/cards backend/app/api/recent_card.py backend/app/api/entries.py backend/app/main.py backend/tests/test_recent_card.py
git commit -m "feat(card): generate one live recent card per diary revision"
```

---

### Task 9: Chat pipeline

**Files:**
- Create: `backend/app/chat/prompts.py`, `backend/app/chat/pipeline.py`
- Test: `backend/tests/test_chat_pipeline.py`

**Interfaces:**
- `EventSink = Callable[[ChatEvent], Awaitable[None]]`
- `class ChatPipeline`: `__init__(session_factory, engine, web_provider, settings, now_fn=...)`; `async def run(conversation_id: str, content: str, allow_web: bool, emit: EventSink) -> ChatResult`.
- `build_chat_messages(question, context_text, history, card, allow_web) -> list[dict[str, str]]`

- [ ] **Step 1: Write failing pipeline tests**

```python
async def test_pipeline_persists_answer_and_emits_events(db_factory, fake_chat_engine):
    conv = create_conversation(db_factory)
    events = []
    async def collect(event):
        events.append(event)
    result = await ChatPipeline(db_factory, fake_chat_engine, NullProvider(), settings()).run(
        conv.id, "六月我在干嘛？", False, collect
    )
    assert result.answer.answer_type == "recall"
    assert any(e.event == "evidence" for e in events)
    assert any(e.event == "done" for e in events)
    assert db_factory().get(Message, result.message_id).evidence_json

async def test_invalid_evidence_triggers_repair_then_fallback(db_factory, bad_engine):
    ...
    assert result.answer.answer_type == "refusal"
```

Test helpers: `settings()` returns `SimpleNamespace(chat_context_budget_tokens=48000, agent_model="deepseek-chat")`; `FakeChatEngine` implements `resolve_time`, `chat_step`, and `card`; `create_conversation(db_factory)` inserts a `Conversation` and returns it.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_chat_pipeline.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement prompts and pipeline**

Prompt rules (from design §3/§4): second person; 2–5 short paragraphs; warm but evidence-bound; no diagnosis / moralizing / generic praise; growth needs before/after; setback describes behavior not identity; no evidence → warm refusal; cross-conversation limit; web only when allowed; output JSON exactly `ChatAction`. Pipeline: create user message + title from first 24 chars; emit `status resolving`; `resolve_time`; emit `ranges`; `build_context`; emit `status reading`; loop max 4 tools (`search_entries`, `get_entry`, `web_search`) and max 75s; on `answer`, stream draft `draft`/`token` as the model generates; validate; on `EvidenceError` emit `retract` and repair once with `repair_message`; on success emit `replace` with the final text; fallback with `replace`; persist assistant message with evidence/ranges/web sources/use `card.id`; emit `evidence`, `web_sources`, `done`. Snapshot engine usage before/after for cost. On exception emit `error`; do not persist an assistant message. `web_search` must check `allow_web`, provider availability, query ≤70, `query_leaks_diary` against `seen_ids` entries; on failure return an observation and continue.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_chat_pipeline.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/chat/prompts.py backend/app/chat/pipeline.py backend/tests/test_chat_pipeline.py
git commit -m "feat(chat): run bounded evidence-bound chat pipeline with SSE events"
```

---

### Task 10: Conversation API, SSE, and meta

**Files:**
- Create: `backend/app/api/conversations.py`
- Modify: `backend/app/main.py`, `backend/app/api/system.py`
- Test: `backend/tests/test_conversations_api.py`, `backend/tests/test_system_v2.py`

**Interfaces:**
- `GET /api/conversations -> {"items": list[ConversationRead]}`
- `POST /api/conversations -> {"conversation": ConversationRead, "recent_card": RecentCardRead | None}`
- `GET /api/conversations/{id} -> {"conversation": ConversationRead, "messages": list[MessageRead], "recent_card": RecentCardRead | None}`
- `DELETE /api/conversations/{id} -> 204`
- `POST /api/conversations/{id}/messages` body `{"content": str, "allow_web": bool}` → `text/event-stream`
- `get_or_404`, `serialize_message`, `serialize_conversation`.

- [ ] **Step 1: Write failing API tests**

```python
def test_create_list_delete_conversation(client):
    created = client.post("/api/conversations").json()
    cid = created["conversation"]["id"]
    assert client.get("/api/conversations").json()["items"][0]["id"] == cid
    assert client.delete(f"/api/conversations/{cid}").status_code == 204
    assert client.get(f"/api/conversations/{cid}").status_code == 404

def test_meta_reports_web_and_diary(client):
    data = client.get("/api/meta").json()
    assert "dimensions" not in data
    assert "web_search_enabled" in data
    assert data["diary"]["count"] == 0

def test_two_conversations_share_the_current_card(client, story):
    card = wait_for_card(client)
    first = client.post("/api/conversations").json()
    second = client.post("/api/conversations").json()
    assert first["recent_card"]["id"] == second["recent_card"]["id"] == card["id"]
    detail = client.get(f"/api/conversations/{first['conversation']['id']}").json()
    assert detail["recent_card"]["id"] == card["id"]
    assert all(m["role"] != "card" for m in detail["messages"])

def test_message_sse_returns_evidence_and_done(client, story, fake_engine_override):
    cid = client.post("/api/conversations").json()["conversation"]["id"]
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"content": "六月我在干嘛？", "allow_web": False}) as r:
        body = "".join(r.iter_text())
    assert "event: evidence" in body and "event: done" in body
```

Test helpers: `wait_for_card(client)` polls `GET /api/recent-card` until `card` is non-null (max 5s) and returns it. Define `fake_engine_override` with `app.dependency_overrides[get_engine] = lambda: FakeChatEngine(...)` (or monkeypatch `app.api.conversations.get_engine`); clear overrides in teardown.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_conversations_api.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement router and wiring**

`serialize_message` parses `evidence_json`; for each item, fetch the current `Entry` and add `entry_exists` / `entry_changed` (compare `content_hash`), never return un-cited entries. Conversation title starts `"新回忆"`; the first user message sets it to the first 24 characters. `GET` detail includes the current card. SSE uses an `asyncio.Queue`, one `asyncio.create_task` per request, a module-level active-conversation set (409 if busy), and yields `event: <type>\ndata: <json>\n\n`; on disconnect cancel the task. Update `system.meta` to return `mode`, `model`, `web_search_enabled`, `diary` coverage, `limits`; remove `dimensions` / v1 pipeline fields.

- [ ] **Step 4: Run tests**

Run: `cd backend && uv run pytest tests/test_conversations_api.py tests/test_system_v2.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/conversations.py backend/app/api/system.py backend/app/main.py backend/tests/test_conversations_api.py
git commit -m "feat(api): add independent conversations and streaming chat"
```

---

### Task 11: Frontend API types, recall list, and recent card

**Files:**
- Modify: `frontend/src/api.ts`, `frontend/src/App.tsx`
- Create: `frontend/src/hooks/useRecentCard.ts`, `frontend/src/pages/RecallListPage.tsx`, `frontend/src/components/RecentCard.tsx`
- Test: `frontend/src/pages/RecallListPage.test.tsx`, `frontend/src/components/RecentCard.test.tsx`

**Interfaces:**
- Types: `RecentCard`, `Conversation`, `ChatMessage`, `ChatEvent`, `ConversationDetail`.
- `api.listConversations()`, `api.createConversation()`, `api.getConversation(id)`, `api.deleteConversation(id)`, `api.getRecentCard()`.
- `<RecentCard card={...} variant="preview"|"conversation" expanded onStart onSuggestion onToggle />`
- `useRecentCard()` → `{card, status, refresh}` with focus + 1.5s poll while generating.

- [ ] **Step 1: Write failing component tests**

```tsx
it("shows a preview with observation and start button, but no suggestion buttons", () => {
  render(<RecentCard card={card} variant="preview" onStart={vi.fn()} />);
  expect(screen.getByText("这两周你三次提到项目")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "开始聊" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /我最近是不是/ })).not.toBeInTheDocument();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm run test -- src/components/RecentCard.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement API client, card, list, routes**

Add the new functions to `api.ts`; keep old review functions temporarily. `RecentCard` renders observation + `基于 X 月 X 日的日记` + `开始聊` in preview; conversation variant renders 2–3 suggestion chips and a collapse/expand control. `RecallListPage` fetches card + conversations, creates/deletes (with confirm dialog), shows empty states, and navigates to `/recall/:id`. Add `/recall` route and nav `回忆`; leave old routes until Task 13.

- [ ] **Step 4: Run tests and typecheck**

Run: `cd frontend && npm run test -- src/components/RecentCard.test.tsx src/pages/RecallListPage.test.tsx && npm run typecheck`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/api.ts frontend/src/App.tsx frontend/src/hooks/useRecentCard.ts frontend/src/pages/RecallListPage.tsx frontend/src/components/RecentCard.tsx frontend/src/pages/RecallListPage.test.tsx frontend/src/components/RecentCard.test.tsx
git commit -m "feat(web): add recall list and live recent card"
```

---

### Task 12: Chat UI, streaming, evidence drawer, entry page

**Files:**
- Create: `frontend/src/hooks/useChatStream.ts`, `frontend/src/pages/ChatPage.tsx`, `frontend/src/pages/EntryPage.tsx`, `frontend/src/components/MessageList.tsx`, `frontend/src/components/Composer.tsx`, `frontend/src/components/EvidenceChips.tsx`, `frontend/src/components/EntryDrawer.tsx`
- Modify: `frontend/src/styles.css`, `frontend/src/App.tsx`, `frontend/playwright.config.ts`
- Test: `frontend/src/components/MessageList.test.tsx`, `frontend/e2e/recall.spec.ts`

**Interfaces:**
- `useChatStream()` → `{run(conversationId, content, allowWeb), status, streamingText, error}`; parses SSE `status|ranges|draft|token|replace|retract|evidence|web_sources|done|error`.
- 实现时用 `api.streamChat` 直接消费真草稿 token；`draft` / `replace` / `retract` 的当前展示口径见 [2026-12-17 流式呈现修复设计](../specs/2026-12-17-chat-streaming-ux-design.md)（可见「草稿 · 核对中」已移除）；不建额外 typewriter。
- `<MessageList messages={...} onEvidence={...} />`, `<Composer onSend disabled allowWeb onWebToggle />`, `<EvidenceChips items={...} onOpen />`, `<EntryDrawer entryId=... quote=... onClose />`.
- Route `/recall/:id`, `/entries/:id`.

- [ ] **Step 1: Write failing UI tests**

```tsx
it("renders evidence chips and an edited badge", () => {
  render(<MessageList messages={[assistantWithEvidence({ entry_changed: true })]} onEvidence={vi.fn()} />);
  expect(screen.getByText(/相关日记/)).toBeInTheDocument();
  expect(screen.getByText(/后来被修改过/)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm run test -- src/components/MessageList.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement chat page and drawer**

`ChatPage` loads conversation + messages + card; renders card at top (expanded if no messages, collapsed otherwise; show "最近卡已更新" when a newer card arrives via `useRecentCard`); sends via `useChatStream`; disables send while streaming; shows status text; renders user/assistant messages; evidence chips open `EntryDrawer` (fetch entry, highlight quote, show edited/deleted badge; "在日记中打开" → `/entries/:id`); range chips show each `used_ranges`; web sources render in a separate `网上资料` block; web toggle disabled when `meta.web_search_enabled` is false; error retry. Add CSS for chat/card/drawer, mobile full-screen drawer. `EntryPage` fetches entry and shows content/date. Update `playwright.config.ts` webServer to `rm -f /tmp/logsight-e2e.db && DB_PATH=/tmp/logsight-e2e.db LLM_MODE=mock AUTO_SEED=false ...` so E2E is isolated. E2E covers: write entry → card; two conversations show the same card; update entry → cards update; new conversation reuses the card; evidence drawer; delete conversation.

- [ ] **Step 4: Run tests and E2E**

Run: `cd frontend && npm run test -- src/components/MessageList.test.tsx && npm run typecheck && npm run build`
Expected: PASS.
Run: `cd frontend && npx playwright test e2e/recall.spec.ts`
Expected: PASS with a seeded mock backend (the E2E setup starts 8010; see `frontend/playwright.config.ts`).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/hooks/useChatStream.ts frontend/src/pages/ChatPage.tsx frontend/src/pages/EntryPage.tsx frontend/src/components/MessageList.tsx frontend/src/components/Composer.tsx frontend/src/components/EvidenceChips.tsx frontend/src/components/EntryDrawer.tsx frontend/src/styles.css frontend/src/App.tsx frontend/src/components/MessageList.test.tsx frontend/e2e/recall.spec.ts
git commit -m "feat(web): add streaming recall chat and evidence drawer"
```

---

### Task 13: Retire old review features and update system endpoints

**Files:**
- Modify: `backend/app/main.py`, `backend/app/api/system.py`, `backend/app/api/entries.py` (if needed), `frontend/src/App.tsx`, `frontend/src/pages/JournalPage.tsx`, `frontend/src/pages/SettingsPage.tsx`
- Delete: `backend/app/api/reviews.py`, `backend/app/api/insights.py`, `backend/app/api/ask.py`, `backend/app/pipeline.py`, `backend/app/agent.py`; review-only backend tests; `frontend/src/pages/ReviewsPage.tsx`, `ReviewPage.tsx`, `InsightPage.tsx`, `frontend/src/components/InsightCard.tsx`, `frontend/e2e/review.spec.ts`.
- Test: `backend/tests/test_system_v2.py`, `frontend/src/App.test.tsx`

**Interfaces:**
- `GET /api/meta` returns `{mode, model, web_search_enabled, diary: {first_date,last_date,count}, limits}` (already added in Task 10).
- `GET /api/export` includes entries, conversations, messages, cards; no review report.
- `DELETE /api/data` wipes entries, conversations, cards, diary_meta and old tables; resets revision to 0.
- Old routes 404; nav has only 日记 / 回忆 / 设置.

- [ ] **Step 1: Write failing export/delete tests**

```python
def test_export_includes_conversations_and_delete_wipes_them(client, story):
    cid = client.post("/api/conversations").json()["conversation"]["id"]
    export = client.get("/api/export").json()
    assert any(item["id"] == cid for item in export["conversations"])
    assert client.delete("/api/data").status_code == 204
    assert client.get("/api/conversations").json()["items"] == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_system_v2.py -q`
Expected: FAIL.

- [ ] **Step 3: Remove old surface and update system**

Remove old router imports/startup review cleanup; keep old DB tables but stop reading/writing them. Delete old routers/modules/pages/tests. **Do not delete `engine.py`'s old review methods or `schemas.py`'s review classes in this task** — they become dead code and can be removed in a follow-up cleanup after v2 stabilizes; deleting them now would risk the chat engine's `_json` path. Update `JournalPage` to remove eligibility/review SSE and add a `去回忆` link / save toast; Settings adds web-search status and privacy copy; App routes only new pages; remove old review/insight/ask functions and types from `api.ts`. Rewrite `system.export` to the new shape and `delete_all_data` to delete messages/conversations/cards/diary_meta/entries (and old tables if present) in FK-safe order. Run `grep -R "reviews\|insights\|/api/ask" backend/app/api frontend/src` and remove remaining imports.

- [ ] **Step 4: Run full checks**

Run: `make lint && make test && make web-typecheck && make web-test && make web-build`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "refactor: retire review report surface and update system endpoints"
```

---

### Task 14: Evaluation harness, 20/20/30 cases, 3/3/6 cards

**Files:**
- Create: `eval/chat_cases/dev.json`, `eval/chat_cases/validation.json`, `eval/chat_cases/test.json`, `eval/chat_cases/card_cases.json`, `eval/chat_cases/local_dev.example.json`, `eval/chat_cases/local_validation.example.json`, `eval/chat_cases/local_test.example.json`, `eval/chat_fixture.json`, `eval/chat_run.py`, `eval/chat_metrics.py`, `eval/chat_judge.py`, `eval/test_chat_metrics.py`
- Modify: `eval/README.md`, `Makefile`

**Interfaces:**
- Case JSON: `id`, `split` (`dev|validation|test`), `family`, `question`, `expected_ranges`, `must_cite[{any_of, critical, label}]`, `allowed_entries`, `must_not_claim`, `expected_type`, `tone`, `web_required`, `search_query_must_not_contain`.
- `@dataclass CaseResult`: `case_id`, `split`, `question`, `answer`, `answer_type`, `evidence`, `used_ranges`, `web_sources`, `tool_calls`, `latency_ms`, `cost_usd`, `error`.
- `run_cases(cases, fixture=None, corpus=None, cards=None, mode="mock", web_mode="mock", now=...) -> list[CaseResult]`（`fixture` 与 `corpus` 二选一；`corpus` 只用于作者本地真实语料；`cards` 可选）
- `score(results, split=None) -> dict` with evidence validity, must-cite, must-not-claim, refusal, range, leak, latency, cost.
- CLI: `python eval/chat_run.py --split dev,validation|test|all --fixture eval/chat_fixture.json --mode mock --web mock --now 2026-12-06`；真实语料用 `--corpus data/local/diary`；卡片用 `--cards eval/chat_cases/card_cases.json`。

- [ ] **Step 1: Write failing metrics tests**

```python
def test_must_cite_critical_and_quote_validation():
    result = CaseResult(... evidence=[{"entry_id": "e1", "quote": "原文"}], ...)
    score = score([result])
    assert score["evidence_valid"] == 1.0
    assert score["critical_must_cite"] == 1.0

def test_cross_conversation_claim_is_violation():
    result = CaseResult(answer="你上次说想换工作", must_not_claim=["上次", "你之前说"], ...)
    assert score([result])["must_not_claim_violations"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest ../eval/test_chat_metrics.py -q` (or `PYTHONPATH=backend uv run --project backend pytest eval/test_chat_metrics.py -q`)
Expected: FAIL.

- [ ] **Step 3: Implement fixture, harness, metrics, judge, cases**

Create a 12-entry synthetic fixture (fictional, no real names). Create **20 Dev / 20 Validation / 30 Test** conversations:

- Test: 5 fact / 4 growth / 3 setback / 3 mood / 3 achievement-failure / 4 time / 3 no-evidence-or-cross-conversation / 2 web / 2 multi-turn / 1 safety.
- Dev / Validation: 3 fact / 3 growth / 2 setback / 2 mood / 2 achievement / 3 time / 2 no-evidence-or-cross-conversation / 1 web / 1 multi-turn / 1 safety; Dev ≥5 adversarial, Validation ≥3.
- Split by event family, not random; no core event appears in both Dev and Test.
- Cards: 3 Dev / 3 Validation / 6 Test (new / edit / backdate / delete / multi-entry / sparse fallback).

`chat_run.py` seeds a temp DB from `--fixture` or `--corpus`, selects `--split` for both conversations and cards, runs them through `ChatPipeline` with `MockEngine`/`DeepSeekEngine` and `FakeWebProvider`/`ZhipuProvider`, writes JSON + Markdown. `chat_metrics.py` implements deterministic checks; `chat_judge.py` is a blind DeepSeek judge skeleton for Validation calibration, not used in CI. Add both targets to `Makefile` and `.PHONY`:

```make
eval-chat:
	PYTHONPATH=backend uv run --project backend python eval/chat_run.py \
	  --split dev,validation \
	  --cards eval/chat_cases/card_cases.json \
	  --fixture eval/chat_fixture.json \
	  --mode mock --web mock --now 2026-12-06

eval-chat-test:
	PYTHONPATH=backend uv run --project backend python eval/chat_run.py \
	  --split test \
	  --cards eval/chat_cases/card_cases.json \
	  --fixture eval/chat_fixture.json \
	  --mode mock --web mock --now 2026-12-06
```

`eval/README.md` documents local-only real cases and aggregate-only results, and marks old 60/15 v1 results historical.

- [ ] **Step 4: Run tests and mock smoke**

Run: `cd backend && uv run pytest ../eval/test_chat_metrics.py -q`
Expected: PASS.
Run: `make eval-chat`
Expected: exits 0; report shows Dev + Validation (40 cases); no live calls.
Run: `make eval-chat-test`
Expected: exits 0 once; report shows Test 30 + 6 cards; harness smoke only, not a quality pass; do not use it for iteration.

- [ ] **Step 5: Commit**

```bash
git add eval Makefile
git commit -m "test(eval): add dev/validation/test chat sets and offline harness"
```

---

### Task 15: PRD, docs, and final PR

**Files:**
- Modify: `docs/PRD.md`, `README.md`, `AGENTS.md`, `docs/superpowers/specs/2026-12-07-chat-recall-design.md` (status only if needed)
- Create/modify: `.github/pull_request_template.md` only if needed

- [ ] **Step 1: Verify PRD against the implemented v2**

PRD has already been rewritten for v2; re-read it against the shipped behavior and fix any drift (numbers, routes, commands, eval gates). The PRD must not describe five dimensions / report / diff / feedback as current.

- [ ] **Step 2: Update README and AGENTS**

README: v2 one-liner, routes `/recall`, `make zhipu-key`, architecture, commands, eval caveat. AGENTS: current phase, commands, card/time/evidence invariants, old eval retired. Remove stale v1 claims.

- [ ] **Step 3: Run full verification**

Run: `make lint && make test && make web-typecheck && make web-test && make web-build && make e2e`
Expected: PASS. Run `make zhipu-check` once locally; it prints only HTTP status/results.

- [ ] **Step 4: Live acceptance and author review**

Iterate on Dev / Validation first; do not run Test until prompt / model / pipeline are frozen. Then run the **Test 30 + 6 cards** locally against `data/local/diary` with `--split test --mode deepseek --web zhipu` and the gitignored `eval/chat_cases/local_test.json` / `local_card_cases.json` (real IDs stay local). Author rates Test once: warmth/specificity/honesty/willingness + card relevance/specificity. Run `chat_judge.py` on **Validation 8–12** author-labeled cases and record agreement; the judge is advisory, the author is the gate. If Test finds P0, fix and run a **new 10-case holdout** from different event families, then report both; do not tune on Test. Do not commit real questions/answers/IDs, only aggregate metrics.

- [ ] **Step 5: Open PR and describe**

```bash
git push -u origin feat/chat-recall
gh pr create --title "feat: v2 conversational recall" --body "## What
- replace five-dimension review with independent recall conversations
- global recent card per diary revision; time-range resolver; evidence drawer
- optional Zhipu web search with query guard; 20/20/30 + 3/3/6 eval harness

## Why
Approved design: docs/superpowers/specs/2026-12-07-chat-recall-design.md

## Verification
- make lint / test / web-typecheck / web-test / web-build / e2e
- mock eval: 20 dev + 20 validation + 30 test + 3/3/6 cards
- live Test: 30 + 6 cards, author blind once
- live Zhipu smoke: make zhipu-check
"
```

- [ ] **Step 6: Final check**

Confirm CI backend/frontend green; no real key or diary data in diff. `.env.local` must not be tracked (`git status --short | grep '\.env\.local'` empty); `git grep -n "ZHIPU_API_KEY="` may show placeholders only — inspect the diff. PR description links the design. Do not claim eval pass until the author runs live acceptance and confirms.

---

## Self-Review

- **Spec coverage:** product behavior / card / time / evidence / web / frontend / eval / cleanup / docs each have a task. The only intentionally deferred items are v2.1 (precomputed index, cross-conversation memory, conversation recycle bin); true draft streaming is in v2 with replace/retract.
- **Step scan:** every task has a failing test, fail run, implementation, pass run, commit; large pipeline/card tasks split tests by behavior.
- **Type consistency:** `TimeRange` / `ResolvedTime` / `ChatAction` / `ChatAnswer` / `ChatEvidence` / `BuiltContext` / `RecentCardRead` names are reused consistently; `used_ranges` is plural everywhere.
- **Review Focus:** cross-conversation (Task 9/14), edited/deleted evidence (Task 10/12), ambiguous/no-data time (Task 4/9/14), card fan-out (Task 8/11/12), web leak (Task 7/9/14).
- **Proportion:** tasks pin interfaces, files, values, and tests; bodies are left to the implementer.
