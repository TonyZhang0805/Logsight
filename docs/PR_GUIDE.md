# Logsight PR 规范

> 适用：`main` 之外的所有改动；单人开发 + AI 辅助
> 关联：[PRD](PRD.md) · [v2 架构与评测设计](superpowers/specs/2026-12-07-chat-recall-design.md) · [v2 开发计划](superpowers/plans/2026-12-07-chat-recall-v2.md)
> PR 模板：[.github/pull_request_template.md](../.github/pull_request_template.md)

## 1. 原则

- **小步、单一目的、可回滚。** 一个 PR 只做一件事。
- **一个 Task = 一个 PR。** Task 来自开发计划；PR 标题/描述里写清 Task 编号。
- **例外**：PRD/设计/计划/规范等前置文档 PR 可以不对应 Task；仍遵守大小、检查、隐私规则。
- **先测试，后实现；CI 绿色才合并。**
- **文档、评测、代码同 PR。** 行为/指标/命令变了，PRD、设计文档、AGENTS.md 一起改。
- **不把真实日记、人名、密钥带进仓库、PR、截图。**
- **不为分数改尺子**；改 rubric/judge 必须单独说明并重新 baseline。

## 2. 分支模型

- `main` 是主分支，受保护；**不直接 push**。
- 从最新 `main` 切出；一个分支只做一件事；合并后删除。
- 命名：

| 前缀 | 用途 | 例子 |
|---|---|---|
| `feat/` | 新功能 | `feat/api-entries` |
| `fix/` | 修 bug | `fix/chat-evidence` |
| `docs/` | 文档 | `docs/dev-plan-and-pr-guide` |
| `test/` | 只加/改测试 | `test/evidence-validator` |
| `refactor/` | 不改行为 | `refactor/chat-pipeline` |
| `chore/` | 脚手架/依赖/CI | `chore/scaffold` |
| `perf/` | 性能 | `perf/extraction-cache` |

- area 建议：`api` / `web` / `chat` / `card` / `web-search` / `eval` / `db` / `docs`。
- 例：`feat/chat-pipeline`、`feat/recall-list`、`feat/recent-card`、`feat/zhipu-web-search`。

## 3. Commit 规范

- 用 Conventional Commits：`<type>(<scope>): <summary>`
- type：`feat` / `fix` / `docs` / `test` / `refactor` / `chore` / `perf` / `ci` / `build`。
- scope：`api` / `web` / `chat` / `card` / `web-search` / `eval` / `db` / `docs`。
- summary 用祈使句、英文、不超过 72 字符；不要句号。
- 正文写 **why**，不写 what；breaking change 用 `!` 并在 footer 写 `BREAKING CHANGE:`。
- 例：

```bash
git commit -m "feat(chat): enforce diary evidence in answers"
git commit -m "feat(card): generate one live card per revision"
git commit -m "feat(web): add zhipu search with query guard"
git commit -m "docs: align PRD and v2 design"
```

- 不提交：`data/local/`、`.env*`、密钥、真实人名/日记、生成物、`node_modules`、`__pycache__`。

## 4. PR 标题与大小

- 标题同 commit 格式：`feat(chat): add streaming recall pipeline`。
- 目标：**≤400 行改动、≤10 个文件**。超过就拆；脚手架、lockfile、迁移可例外，在描述里说明。
- WIP 用 Draft PR；不要用 Draft 作为“先合并再说”的借口。
- 一个 PR 只对应一个 Task；如果顺手改了别的，拆出去。

## 5. PR 描述

必须使用 [PR 模板](../.github/pull_request_template.md)，至少包含：

- **What**：改了什么，一段话。
- **Why**：对应 Task / PRD 章节 / bug；链接。
- **How verified**：实际跑过的命令和结果。
- **Eval impact**：改 prompt/pipeline/model 时必填；before/after 表。
- **Risk / rollback**：最坏情况、怎么回滚。
- **Checklist**：见模板。

## 6. 必过检查

仓库脚手架之后，命令由 `Makefile` 提供：

| 检查 | 命令 | 何时必须 |
|---|---|---|
| Backend lint | `make lint` | 所有后端改动 |
| Backend tests | `make test` | 所有后端改动 |
| Frontend typecheck | `make web-typecheck` | 所有前端改动 |
| Frontend tests | `make web-test` | 所有前端改动 |
| Frontend build | `make web-build` | 所有前端改动 |
| E2E | `make e2e` | 改 UI/路由/关键流程 |
| Eval v2 dev/val | `make eval-chat`（20 dev + 20 validation + 3/3 卡，mock） | 改 prompt / context / evidence / card / web / pipeline |
| Eval v2 test | `make eval-chat-test`（30 + 6 卡，冻结后只跑一次） | 发布前 / 最终交付 |
| Eval v2 live | `python eval/chat_run.py --split test --mode deepseek --web zhipu`（作者本地） | 发布前 / 最终交付 |
| Privacy grep | `git diff --name-only \| grep -E '^data/local/'` | 每个 PR |

- 任何一项红，不合并。
- 评测不是 CI 的默认项（成本）；改 prompt/pipeline/model 时手动跑 `make eval-chat`，并在 PR 里贴报告路径。
- **Test 不用于迭代**：`make eval-chat-test` 只在冻结后跑一次；不要根据 Test 改 prompt 再宣称通过。
- v1 旧 eval harness 已移除，不再作为 v2 验收；不要用旧 60 / 15 条数字。
- 评测报告放 `eval/results/<date>-<version>.md`；PR 里链接。

## 7. 评测门禁

以下改动必须带评测：

- 改 chat prompt、时间解析 prompt、卡片 prompt、few-shot；
- 改上下文预算 / 全量 or 紧凑切换 / 时间解析规则；
- 改模型、temperature、max tokens；
- 改 evidence / quote / seen_ids / 范围规则；
- 改最近卡生成 / 复用 / 兜底；
- 改联网 provider / 查询护栏；
- 改 judge / rubric。

PR 必须写：

- `eval_set_version`、`prompt_version`、`pipeline_version`、`model_config`；
- before/after 指标表（至少 evidence、critical must-cite、范围越界、refusal、must-not-claim、web leak、author warmth/specificity、cost/latency）；
- 失败样例与原因；
- 是否触碰 Test / 新 holdout（应为否）；
- 护栏指标是否退化。

规则：

- 没有提升或护栏退化 → 不合并。
- 不在 Test 上调参；Test 冻结后只跑一次；Dev / Validation 可以迭代。
- 改 rubric/judge 要单独 PR，并重新 baseline；不要和产品改动混在一起。
- 不允许“把 rubric 改松”来让分数变好。
- 不把旧 v1 的 must-catch / change accuracy 混进 v2 报告；口径不同。
- Judge 只在 Validation 8–12 条作者标签上校准；低于 80% 时只做 triage，不当作 gate。

## 8. 隐私与文档门禁

- diff/截图里不能出现真实日记、人名、地名、API key。
- 不提交 `data/local/`；`git check-ignore -v data/local/diary/2026-06.md` 必须命中。
- UI 截图用匿名 sample 或空白测试数据。
- 行为/指标/命令变化：同 PR 更新 `docs/PRD.md`、设计文档、`AGENTS.md`。
- 数据库迁移：`alembic upgrade head` 和 `alembic downgrade -1` 都要在副本上验证；迁移 PR 说明回滚方式。

## 9. 合并

- **Squash merge**；删除分支；`main` 保持线性。
- 合并前：CI 绿、评测门禁过、自我 review 完、无隐私问题。
- 合并后：`git checkout main && git pull --ff-only`；勾掉开发计划里的 Task；关掉分支。
- 回滚：`git revert <squash-commit>`；数据迁移用 `alembic downgrade`；本地数据先备份。
- 不 force push 到 `main`；不删除 `main`。

## 10. 分支保护建议（GitHub）

建议在 GitHub 设置：

- Require a pull request before merging；
- Require status checks to pass（backend + frontend CI）；
- Require linear history；
- Do not allow force pushes；
- Do not allow deletions；
- 可选：Require 1 approval（单人项目可用自我 review + 大 PR 的新 subagent review 代替）。

不要求现在就开启；开启后按上面的流程走。

## 11. 单人 + AI 的工作流

1. 从开发计划选一个 Task，建分支（如 `feat/chat-pipeline`）。
2. 写失败测试 → 实现 → 跑 `make` 检查。
3. `git diff` 自我 review；跑隐私 grep；看有没有顺手改别的。
4. 用模板开 PR；WIP 用 Draft；贴评测报告（如需要）。
5. CI 绿、门禁过 → squash merge。
6. 回 `main`、pull、勾掉计划 Task、删分支。

大 PR（>400 行或核心 pipeline/eval）建议让一个 fresh subagent 做 review，重点看：证据是否可回指、错误处理、隐私、评测口径。

## 12. 反例（看到就退回）

- 一个 PR 混合重构 + 新功能 + 改 prompt。
- 没有测试/评测，靠“我看着能跑”。
- 把 `data/local/`、`.env`、真实截图提交。
- 改 rubric/judge 让分数变好。
- 在 Test / 新 holdout 上调参。
- 直接 push `main`、force push、合并红 CI。
- PR 描述只写“update”，没有 why/怎么验证。
- 一个 PR 改 20 个文件、800 行，无法 review。
