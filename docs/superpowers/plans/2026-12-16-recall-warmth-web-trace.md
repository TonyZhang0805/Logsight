# Recall Warmth & Web-Search Visibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 按作者人评把回忆回答改得更有情绪价值，并让每条回答的联网搜索可核对；补上真实卡片人评与联网性能测量。

**Architecture:** 回答温度只改 system prompt，不加模型调用、不改证据门禁。联网可见性由 pipeline 记录安全查询轨迹，存入 `messages.web_searches_json`，API 返回，前端在每条助手消息下显示。卡片人评与性能测量是本地评估产物，不改评分尺子。

**Tech Stack:** FastAPI / Pydantic v2 / SQLAlchemy 2 / Alembic / SQLite；React 19 + TypeScript + Vitest + Playwright；DeepSeek / 智谱 Web Search（仅本地 live）。

**Spec:** [2026-12-16-recall-warmth-and-web-visibility-design.md](../specs/2026-12-16-recall-warmth-and-web-visibility-design.md)

## Global Constraints

- 真实日记、真实回答、人名、密钥不进仓库；本地文件只放 `data/local/`。
- 不为了温度编造经历、进步或感受；证据门禁、时间范围、安全规则不变。
- 不用「亲亲」「抱抱」等亲昵称呼或撒娇口吻；不诊断、不承诺「一定会好起来」。
- 默认 2–5 段、120–350 字、最多一个轻追问。
- 不重跑或声称通过合成 Test 30+6；不改 rubric / judge。
- 被 8 字 n-gram 护栏拦下的 query 不发送、不保存、不显示。
- 所有检查通过才提交；隐私检查 `git diff --name-only | grep -E '^data/local/'` 必须为空。

## Review Focus

- `web_search` 被调用但供应商超时 / 抛错 / 返回空列表时，仍应在消息里留下状态，不能显示成「已联网 N 条」。
- 返回的 `web_searches` 为 `null` 的旧消息不应被说成「未联网」；新的未使用消息是 `[]`，要显示「本次未联网」。
- 隐私护栏拦下的 query 可能含日记原文，不能写进 `query` 字段或 UI 文案。
- 请求失败 / 被取消时不能持久化半截助手消息；用户消息已有，助手消息不写（沿用原事务行为）。
- 现有 `消息` 构造与序列化调用点（不仅是正常路径，也包括 fallback / 修复后回答）必须都写入同一份轨迹，避免 `ok` 来源却显示未联网。

---

### Task 1: Prompt 增加「情绪价值」动作

**Files:**
- Modify: `backend/app/chat/prompts.py` — `PERSONA_PROMPT`
- Test: `backend/tests/test_chat_pipeline.py::TestChatPrompt`

**Interfaces:**
- Consumes: `build_chat_messages(...) -> list[dict[str, str]]`
- Produces: `PERSONA_PROMPT` 含 `【情绪价值】` 规则；回答形状不变。

- [x] **Step 1: 写失败断言**

在 `TestChatPrompt.test_prompt_is_second_person_and_forbids_diagnosis_and_cross_conversation` 增加：
- `assert "【情绪价值】" in system`
- `assert "亲亲" in system`（表示明确禁止昵称的规则存在）
- `assert "已经走到这里" in system`（具体鼓励示例存在）
并断言 `"120–350"` 仍然存在。

- [x] **Step 2: 运行测试确认失败**

Run: `cd backend && uv run pytest tests/test_chat_pipeline.py::TestChatPrompt -q`
Expected: FAIL（缺少 `【情绪价值】`）。

- [x] **Step 3: 写规则**

在 `PERSONA_PROMPT` 的 `【语气与形态】` 之后加入：

```text
【情绪价值】
- 回答事实后不要停在流水账或分析上。只要问题或日记里有努力、受挫、疲惫、委屈、孤独、焦虑、失去、成就或坚持，
  就在事实之间或结尾留一句具体的回应：先说这有多不容易，再给一句轻轻的肯定、鼓励或可做到的小提醒。
  比如「那阵子你一边……一边……，真的很不容易」「已经走到这里了，今天先别逼自己，早点休息」。
- 回应要贴着这次的具体细节，不空喊「加油」「你很棒」，不强行正能量，不把每段都写成安慰。
  纯事实、没有情绪信号的问题也可以温柔收尾，但不必强行抒情。
- 不用「亲亲」「抱抱」这类昵称或撒娇口吻；不说「你应该」；不评判人格；不承诺「一定会好起来」；不诊断，也不替代专业帮助。
- 情绪很重时先接住，不急着回看全部分析；最多一个轻追问。安慰也要守证据规则，不能为了暖编造经历或进步。
- 用已有的 120–350 字把话说暖，不为安慰额外拉长段数。
```

- [x] **Step 4: 运行测试确认通过**

Run: `cd backend && uv run pytest tests/test_chat_pipeline.py::TestChatPrompt -q`
Expected: PASS。

- [x] **Step 5: 提交**

```bash
git add backend/app/chat/prompts.py backend/tests/test_chat_pipeline.py
git commit -m "feat(chat): add concrete emotional acknowledgment to recall voice"
```

---

### Task 2: 后端持久化联网搜索轨迹

**Files:**
- Modify: `backend/app/chat/schemas.py` — `WebSearchRecord`、`MessageRead`
- Modify: `backend/app/models.py` — `Message.web_searches_json`
- Modify: `backend/app/chat/pipeline.py` — `_ChatTools` 记录，`run` 落库
- Modify: `backend/app/api/conversations.py` — `serialize_message`
- Create: `backend/alembic/versions/9d3e6f2a8b10_message_web_searches.py`（`down_revision = 'c2e8a5f4d910'`）
- Test: `backend/tests/test_chat_pipeline.py`、`backend/tests/test_conversations_api.py`、`backend/tests/test_chat_schemas.py`

**Interfaces:**
- Produces：
  - `class WebSearchRecord(BaseModel): query: str | None; status: Literal[...] ; result_count: int`
  - `MessageRead.web_searches: list[WebSearchRecord] | None = None`
  - `Message.web_searches_json: Mapped[list | None]`
  - `_ChatTools.web_searches: list[dict[str, Any]]`
- Consumes: `_ChatTools.run("web_search", args)`、`ChatPipeline.run()` 的落库路径。

- [x] **Step 1: 写失败测试**

在 `backend/tests/test_chat_pipeline.py`：

1. `test_web_search_allowed_persists_sources` 增加：
   - `assistant.web_searches_json == [{"query": "AI 产品经理 岗位要求", "status": "ok", "result_count": 1}]`。
2. 在 leaky query 测试中断言：
   - `assistant.web_searches_json == [{"query": None, "status": "blocked", "result_count": 0}]`；
   - 原始 query 不出现在该 JSON 的任何值里。
3. 在 blocked-by-allow test 中 status == `"disabled"`；error test 中 status == `"failed"` 且 query 保留（它已通过护栏并发出）。
4. 新增 `test_web_search_no_results_is_recorded`：provider 返回 `[]` → status `"no_results"`、`result_count` 0。
5. 新增 `test_no_web_attempt_message_has_empty_trace`：普通回答 `web_searches_json == []`；用户消息仍为 `None`。

在 `backend/tests/test_conversations_api.py` `test_message_persists_title_counts_and_preview`：
- `assistant["web_searches"] == []`；
- 键集合包含 `"web_searches"`；
- 再断言用户消息 `"web_searches" in ...` 为 `None`（或按序列化行为，用户消息也返回 `null`）。

在 `backend/tests/test_chat_schemas.py` 增补：`MessageRead(..., web_searches=None)` 与含 status 的字典往返。

- [x] **Step 2: 运行测试确认失败**

Run: `cd backend && uv run pytest tests/test_chat_pipeline.py -q -k "web_search or empty_trace"`
Expected: FAIL（字段 / 属性不存在）。

- [x] **Step 3: 实现**

- `schemas.py`：新增 `WebSearchStatus = Literal["ok", "no_results", "failed", "blocked", "disabled", "unavailable", "invalid"]` 与 `WebSearchRecord`；`MessageRead` 加 `web_searches: list[WebSearchRecord] | None = None`。
- `models.py`：`web_searches_json: Mapped[list | None] = mapped_column(JSON, nullable=True)`（不设 default，旧行为 null；pipeline 显式给 []）。
- `pipeline.py`：
  - `_ChatTools.__init__` 加 `self.web_searches: list[dict[str, Any]] = []`。
  - 新增私有方法 `_record_web(self, query: str | None, status: str, result_count: int = 0)`。
  - `_web_search` 每个返回点写入：allow_web false → disabled；web_enabled false → unavailable；空 query / >70 字 → invalid；`query_leaks_diary` → blocked（query 记 `None`）；超时 / 任何搜索异常 → failed（记已发出的 query）；0 条 → no_results；否则 ok + len(results)。
  - `run()` 的 `assistant = Message(... web_searches_json=tools.web_searches if tools.web_searches is not None else [] ...)`：始终写列表（无调用时 `[]`）；用户消息不写该字段（消息创建处保持不传）。
  - 不新增 SSE 事件；现有 `web_sources` / 重载 `GET` 足够。
- `conversations.py` `serialize_message`：解析 `message.web_searches_json`，合法项转 `WebSearchRecord`；`None` 保持 `None`。`MessageRead` 传 `web_searches=`。
- migration：`op.add_column("messages", sa.Column("web_searches_json", sa.JSON(), nullable=True))`；downgrade drop column。用 `batch_alter_table` 以兼容 SQLite。
- 若 `WebSearchRecord` 的验证失败导致旧数据异常，跳过该项（与现有 evidence 的容错一致）。

- [x] **Step 4: 运行后端相关测试**

Run: `cd backend && uv run pytest tests/test_chat_pipeline.py tests/test_conversations_api.py tests/test_chat_schemas.py -q`
Expected: PASS。

- [x] **Step 5: 迁移在 SQLite 副本验证**

```bash
cp logsight.db /tmp/logsight-migration-test.db
cd backend && DB_PATH=/tmp/logsight-migration-test.db uv run alembic upgrade head
DB_PATH=/tmp/logsight-migration-test.db uv run alembic downgrade -1
DB_PATH=/tmp/logsight-migration-test.db uv run alembic upgrade head
```
Expected: 三步成功，现有 messages 的 `web_searches_json` 为 NULL。

- [x] **Step 6: 提交**

```bash
git add backend/app/chat/schemas.py backend/app/models.py backend/app/chat/pipeline.py \
  backend/app/api/conversations.py backend/alembic/versions/... backend/tests/...
git commit -m "feat(web): persist web search trace on assistant messages"
```

---

### Task 3: 前端展示每条回答的联网状态

**Files:**
- Modify: `frontend/src/api.ts` — `WebSearchRecord`、`ChatMessage.web_searches`
- Modify: `frontend/src/components/MessageList.tsx`、`frontend/src/pages/ChatPage.tsx`、`frontend/src/components/Composer.tsx`、`frontend/src/styles.css`
- Test: `frontend/src/components/MessageList.test.tsx`、`frontend/e2e/recall.spec.ts`

**Interfaces:**
- Consumes: `ChatMessage.web_searches: WebSearchRecord[] | null`；`web_sources`。
- Produces: 每条助手消息的可见 `web-trace` 文本 + 原「网上资料」列表；开关 label「允许联网」。

- [x] **Step 1: 写失败测试**

`MessageList.test.tsx`：
- 一个 helper `assistantWithEvidence()` 加 `web_searches: []`。
- 新测试：
  - `web_searches: []` → 出现「本次未联网」；
  - `[{query:"AI 产品经理 岗位要求", status:"ok", result_count:1}]` → 出现 `已联网搜索`、query、`1 条资料`；
  - `[{query:null,status:"blocked",result_count:0}]` → 出现「隐私检查」且不出现原日记片段；
  - `[{query:"x",status:"failed",result_count:0}]` → 出现「联网搜索失败」；
  - `web_searches: null` + 无来源 → 不出现「本次未联网」；`null` + `web_sources` 有来源 → 仍显示「网上资料」。
- E2E `recall.spec.ts`：在回答后加断言 `await expect(page.getByText("本次未联网")).toBeVisible();`（e2e 配置 `WEB_SEARCH_PROVIDER=none` 且 `allow_web` false，故是新消息 `[]`）。

- [x] **Step 2: 运行前端测试确认失败**

Run: `cd frontend && npm run test -- MessageList.test.tsx`
Expected: FAIL（数据字段不存在 / 没有文字）。

- [x] **Step 3: 实现**

- `api.ts`：新增 `WebSearchStatus` / `WebSearchRecord { query: string | null; status: ...; result_count: number }`；`ChatMessage` 加 `web_searches: WebSearchRecord[] | null`。`tempUserMessage` 与测试数据补 `web_searches: null`。
- `MessageList.tsx`：新增本地渲染逻辑（或小函数）按 status 输出 `.web-trace`，规则：
  - `ok`: `已联网搜索「{query}」 · {result_count} 条资料`
  - `no_results`: `联网搜索「{query}」没有找到可用资料`
  - `failed`: `联网搜索失败，这次只依据日记回答`
  - `blocked`: `一次联网查询含日记细节，被隐私检查拦下，没有发出`
  - `disabled`: `这次没有开启联网`
  - `unavailable`: `联网搜索暂不可用，这次只依据日记回答`
  - `invalid`: `一次联网查询无效，没有发出`
  - 数组为空 → `本次未联网`；`null` → 不渲染联网说明（但保留 `web_sources` 块）。
  - 保持不显示被拦 query 的原文。
  - 原来的「网上资料」块继续渲染 `web_sources`。
- `ChatPage.tsx`：`tempUserMessage.web_searches = null`；`status` 展示不变（后端状态文案已改）。
- `Composer.tsx`：复选框 label 从 `联网查公开资料` 改为 `允许联网`，可加 `title="允许 AI 在需要时查公开资料；不确定时以回答下的联网说明为准"`（若 title 影响测试可用 aria-label）。
- `styles.css`：`.web-trace` 使用 `font-family: ui-sans-serif...; font-size: .74rem; color: var(--muted); margin-top: 8px; overflow-wrap: anywhere;` 有 border 分隔时与现有 `.web-block` 区分开。
- 后端 `_status_event("searching_web", ...)` 文案改为 `我在联网查公开资料`（同 Task 2 或这里）。
- 注意 `MessageList` 中 `message.web_sources.length` 对老消息始终数组（API 默认），无需改。

- [x] **Step 4: 运行前端测试与类型检查**

Run: `cd frontend && npm run test -- MessageList.test.tsx && npm run typecheck`
Expected: PASS。

- [x] **Step 5: 提交**

```bash
git add frontend/src/api.ts frontend/src/components/MessageList.tsx \
  frontend/src/pages/ChatPage.tsx frontend/src/components/Composer.tsx \
  frontend/src/styles.css frontend/src/components/MessageList.test.tsx frontend/e2e/recall.spec.ts
git commit -m "feat(web): show whether and what each answer searched online"
```

---

### Task 4: 真实卡片人评、联网性能与验证收尾

**Files:**
- Create (local, gitignored): `data/local/eval/card-review.md`, `data/local/eval/test-review-warmth-v2.md`, `data/local/eval/web-search-perf.md`; update `data/local/eval/README.md`
- Modify (tracked): `docs/PRD.md`、`docs/superpowers/specs/2026-12-07-chat-recall-design.md`、`eval/README.md`、`AGENTS.md`、本设计/计划
- Optionally create: `eval/results/2026-12-16-chat-dev-validation-live.md`（只聚合并已检查无真实问答）

**Steps:**

- [x] **更新文档口径**：PRD 的 FR-4 写入「情绪回应 + 不撒娇称呼」；FR-7 写入每条回答显示「本次未联网 / 已联网 query+条数 / 失败 / 拦截」并持久化；eval README / AGENTS 写清新测试与未完成项。不要用 `Test 通过` 字样。
- [x] **合成 dev+validation live 复跑**（可选但建议）：
  `PYTHONPATH=backend uv run --project backend python eval/chat_run.py --split dev,validation --cards eval/chat_cases/card_cases.json --fixture eval/chat_fixture.json --mode deepseek --web zhipu --now 2026-12-06 --out eval/results/2026-12-16-chat-dev-validation-live.md`
  检查 `errors==0`；记录聚合结果；不跑 test。
- [x] **真实 21 条 live 复跑**：
  `--split test --cases data/local/eval/local_test.json --corpus data/local/diary --mode deepseek --web mock --now 2026-12-15 --out data/local/eval/warmth-recheck-report.md --judge-input data/local/eval/warmth-recheck-judge.json`
  写出 `test-review-warmth-v2.md`：20 条、问题 / 回答 / 证据 / 上次评分 / 空白复评分；`real-time-02` 11-28 仍排除。只用本地文件。
- [x] **L2 judge（仅 triage，可选）**：对 old/new judge input 跑 `chat_judge.py` 或 ad-hoc；不写「已校准」、不当 gate；如用，报告限制。
- [x] **性能**：重跑 6 个公开 query 的直接搜索（可在 `web-search-perf.md` 记 2026-12-16 结果）；用本地 5 条 web_required case（`split: holdout`、`--web zhipu`、真实语料或合成 fixture，勿入验收）测端到端延迟；记录 p50/p95、样本数、是否全部触发 web。不要把 6 次直接搜索当端到端。
- [x] **真实卡片人评**：从本地 DB 的 7 张历史卡中选取有现实证据的样本（例如排除已删 entry 的 rev4，并在表里说明）；写 7 或 6 张的 observation / suggestions / evidence / 评分栏（relevance / specificity / warmth / click_intent，1–5），不把参考答案写死。**不声称已有人评分**。
- [x] **运行全部检查**：`make lint`、`make test`、`make web-typecheck`、`make web-test`、`make web-build`、`make e2e`（先确认 8010 空闲 / 停 API）、`make eval-chat`；迁移副本验证。记录数字。
- [x] **收尾**：`git diff --name-only | grep -E '^data/local/'` 为空；`git status` 干净；提交 docs；如有需要开/更新 PR 并写 Eval impact。

### Task 5（追加）: 真实语料联网人评样例

- 新增 `data/local/eval/local_web_cases.json` 3 条：AI 产品经理岗位要求、小组展示技巧（需联网），以及 11-27 展示感受（`web_required: false, allow_web: true`，允许但不该联网）。
- eval runner：`_case_allows_web` 支持可选 `allow_web`（缺省回退 `web_required`）；`CaseResult.web_searches`；`--judge-input` 带 `web_sources` / `search_queries` / `web_searches`；补离线单测。
- 用 `--web zhipu` 跑 3 条 live → 0 error、L1 全通过、边界未触发搜索、query 泄露 0；生成独立 `data/local/eval/test-review-web.md` 并更新本地 README，不改已有的三份人评表。
- 验证：`make lint`、`make test`、`cd backend && uv run pytest ../eval/test_chat_metrics.py -q`、mock eval；不提交 `data/local/`。
