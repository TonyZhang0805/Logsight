# 卡片情绪邀请 + 联网扩样 Implementation Plan

**Goal:** 按 2026-12-17 第二轮卡片反馈改 suggestions 为情感邀请，并把已认可的 3 条联网人评扩到 7 条。

**Architecture:** 只改 card/web prompt 与 prompt_version + 本地评表 / 真实复测；不改 DB/API/前端。联网扩样复用现有 eval 的 `allow_web` / `--judge-input`，并通过本地真实语料 case 驱动。

**Spec:** [第二轮设计](../specs/2026-12-17-card-invitations-and-web-expansion-design.md)

## Tasks

### Task 1: v4-card 情绪邀请
- Modify `backend/app/cards/prompts.py`：observation 用真心话收束；suggestions 改情感邀请（给温柔评价、看见努力、安慰），必须依据日记、不要事实查问、不要未来/假设。
- Modify `backend/app/engine.py` 末尾约束；`backend/app/cards/generator.py` prompt_version → `v4-card`。
- Test `backend/tests/test_recent_card.py`：prompt 含「情感邀请」「温柔评价」「不要问日期」；prompt_version = v4-card。
- Verify targeted tests, then use `gen_card_recheck.py` on real DB copies -> `card-recheck-v4-raw.json`; write `card-review-v3.md` (old scores preserved).

### Task 2: 联网扩 4 条 + privacy/no-fill 覆盖
- Append `local_web_cases.json`:
  - `real-web-implicit-01`：没明说查，仍应主动搜索。
  - `real-web-privacy-01`：带个人细节，query 不得带日期/症状/物件。
  - `real-web-nofill-01`：11-28 没日记，允许 web 也不能拿网页补个人经历。
  - `real-web-multiturn-01`：两轮，用「那段时间」继承范围。
- `WEB_ALLOWED_PROMPT`：query 只写公开主题词；不能补个人日记空白。
- Tests: `TestChatPrompt` assertions for both.
- 用 `--web zhipu` 跑 7 条；失败就按真实问题修（不得改标签凑过）；先发现隐私 query 带了症状，收紧后过；多轮第二问改成「那段时间」后范围继承通过。

### Task 3: fallback 文案
- `backend/app/chat/evidence.py::_scope_text`：`全部日记` → 展示 `全部`，避免“全部日记的日记里”。
- Test `test_chat_evidence.py` 断言不重复；nofill 重跑。
- 注：这是扩样中发现的既有小 bug，不改别的失败文案。

### Task 4: 文档 / 验证 / PR
- 更新 PRD、2026-12-07 设计、2026-12-17 第一轮设计状态、第一轮 plan、eval README、AGENTS、README、本地 README。
- Run `make lint`, `make test`, `cd backend && uv run pytest ../eval/test_chat_metrics.py -q`, mock eval 40+6.
- Commit & push to `feat/recall-warmth-web-trace`; update PR #7 body; CI green.
- 不提交 `data/local/`、真实回答；不重跑 Test 30+6。

## 验收
- 6 张 v4 卡有 2–3 个可点的情感邀请，依赖日记证据；`card-review-v3.md` 待作者评。
- 7 条联网 case 的 live L1 全过；隐私 query 不带症状/日期；无网页补空白；多轮继承；正文无 URL。
- 旧评分与旧表保留；新 4 条联网与 v4 卡片是作者下一轮要看的唯一新增内容。
