# 卡片温度 / 追问可答 / 联网分区 Implementation Plan

**Goal:** 按 2026-12-17 三份人评，修最近卡温度与不可回答的 suggestions、修联网回答正文混入链接的问题，并用真实数据复测。

**Architecture:** 仅改 system/card prompt 与 prompt_version；不改数据库、API、前端。用真实 DB 副本 + 真实 DeepSeek 生成本地复评卡，用真实语料 3 条复跑联网；所有真实内容留在 data/local。

**Spec:** [2026-12-17 设计](../specs/2026-12-17-card-warmth-and-web-link-separation-design.md)

## 约束

- 真实日记 / 新卡 / 来源与回答不提交；`data/local/` 不进 git。
- 不重跑或改合成 Test 30+6；不改 rubric、不加 judge。
- 不写真实 DB：卡片复测用副本 + 临时更新时间戳，不编造日记内容。
- 旧评分表不覆盖；新复评表单独命名。
- 仍是「心疼但不撒娇」：不用亲亲/抱抱、不空喊、不诊断、不承诺。

## Review Focus

- 模型是否在 suggestion 里问日记没写的未来计划、假设、未记录感受（旧 7 张 click 1.14 的原因）。
- 新卡是否为了暖变得空泛、变长、过度鸡汤，或丢掉具体细节 / evidence。
- 联网回答是否还出现正文 URL /「参考：https…」、是否把网页内容和日记揉在同一段。
- 真实 DB 副本不能污染真实库；生成失败不能破坏旧卡或伪造数据。
- 旧 prompt_version=v2-card 的卡仍在；新卡要带 v3-card。

## Tasks

### Task 1: 卡片 prompt
- Modify: `backend/app/cards/prompts.py`, `backend/app/engine.py`, `backend/app/cards/generator.py` (prompt_version).
- Tests: `backend/tests/test_recent_card.py` assert prompt includes warmth + answerable suggestions; generated card prompt_version = v3-card.
- 运行 `cd backend && uv run pytest tests/test_recent_card.py -q`，失败后实现，再通过。

### Task 2: 联网 prompt 分区
- Modify: `backend/app/chat/prompts.py` (`WEB_ALLOWED_PROMPT`).
- Test: `backend/tests/test_chat_pipeline.py::TestChatPrompt` 断言正文不贴 URL / 另起一段 / 网页不是日记证据。
- Run targeted test。

### Task 3: 真实样卡与联网复测
- 本地脚本（data/local 下或 /tmp）从真实 DB 的一致副本：选 6 条真实日期条目，各自把 `updated_at` 放到上一张卡之后、bump revision，用新 prompt live 生成一张卡；**不改内容 / 真实 DB**。
- 输出 `data/local/eval/card-review-v2.md` 与原始 JSON；评分栏空白，保留旧 `card-review.md`。
- 用 `--corpus data/local/diary --cases data/local/eval/local_web_cases.json --mode deepseek --web zhipu` 重跑 3 条 → `data/local/eval/web-review-v2.md` + report/judge；检查 0 error、L1 全过、query 泄露 0、正文无 URL、边界不搜。保留旧 `test-review-web.md`。
- 若新样卡 suggestions 仍不可回答或正文仍有 URL，继续改 prompt 并重跑；不靠改评分标准。

### Task 4: 文档 / 验证 / 提交
- 更新 `docs/PRD.md`（卡片要求：温度 + suggestions 可答；联网：正文不贴 URL、分区）、`docs/superpowers/specs/2026-12-07-chat-recall-design.md`、`eval/README.md`、`AGENTS.md`、`README.md`、`data/local/eval/README.md`。记录三份评分数（warmth 4.70 …）与复评状态。
- Run `make lint`, `make test`, `cd backend && uv run pytest ../eval/test_chat_metrics.py -q`, `make eval-chat` mock；确认无 `data/local/` staged。
- Commit on `feat/recall-warmth-web-trace`, push; wait for CI green. PR #7 body update with 2026-12-17 results / remaining review tables.
