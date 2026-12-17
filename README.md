# Logsight

单人使用的 AI 日记应用：你写日记；想回忆时，和一个读过你全部日记的 AI 聊天。它只依据日记回答，用第二人称、温柔地说；每条回答下面能点回具体日记。日记一更新，它会生成一张「最近卡」，轻轻告诉你它看到了什么。

> **状态（2026-12-17）**：v2 已通过 PR #5 → #6 → #7 合并进 `main`（合并提交 `5aa6b0a`）；证据门禁 repair（PR #9）与 v1 死代码清理（PR #10）随后合入。后端 / 前端 / E2E / mock eval 通过；真实语料 20 条温度复评达目标（warmth 4.70、willingness 4.75）；卡片改 v4 情感邀请、联网扩到 7 条并已 re-run；新 v4 卡片作者评 warmth / click_intent 4.50，新增 4 条联网评 warmth 4.75、其余 5.00；卡片点击闭环（修后）warmth 4.83、6/6 都「接住」；边界四场景 4/4 成立（specificity / click_intent 4.75）。首次 live Test 未通过，后新 10-case holdout + 2 卡 L1 全绿；原 Test 30 未重跑，不能声称 Test 验收通过。
>
> 本地优先 · 单人 · 不做公开 demo · 不做发布后产品测评
> [PRD](docs/PRD.md) · [v2 设计](docs/superpowers/specs/2026-12-07-chat-recall-design.md) · [v2 实施计划](docs/superpowers/plans/2026-12-07-chat-recall-v2.md) · [PR 规范](docs/PR_GUIDE.md)

## 它是什么

- **不是**又一个日记 + 情绪打卡 app。
- **不是**通用聊天机器人，也**不是**心理治疗。
- 它把「回忆」做成一件有证据的事：每条实质回答都能回指具体日记、原文和日期；没有证据就不说。
- 日记列表每页 10 篇，支持首页 / 上一页 / 下一页 / 末页 / 跳页；列表每篇最多 5 行，点进单篇看完整。
- 写日记有两个入口：列表内联输入，或进入 `/write` 专注写作页；两处共享同一份草稿。草稿在输入时自动保存到本机与服务端，切页、刷新、停止应用再重启后都还在；点「保存日记」后才进入日记列表。
- 编辑已有日记也进入 `/write/:entryId` 专注写作页；编辑中的修改同样自动留草稿，未点「保存修改」时原文不变，再次进入可接着改。新写日记若选了已有日记的日期，会提示「当天已有日记」，可进入当天编辑或退出。新日记默认日期：今天没有日记用今天；今天已有日记则自动用最近的空闲过去日期（已有草稿、手动选的日期不覆盖）。未来日期不可选、也不能保存。
- 回忆是对话，不是报告：没有固定维度、没有 8 条配额、没有 diff 页面。
- 多个独立会话，日记是唯一长期记忆；最近卡是每次日记更新后的共同起点。
- 温柔但不编：看见成长要肯定、看见退步要提醒、看见情绪起伏要安慰、看见成败要回应；心疼但不撒娇，不诊断、不说教、不无脑夸。
- 需要时可以用智谱 Web Search 查公开资料；查询不含日记原文，网页来源与日记证据分开。

## 用户旅程

```text
写日记 → 最近卡更新
      → 回忆列表：看卡 / 新建会话
      → 进入会话：当前卡 + 2–3 个可点追问
      → 问任何问题 → 温柔回答 + 相关日记
      → 点证据回到原文 → 继续追问 / 新建另一个会话
```

主要路由（v2）：

- `/`：日记
- `/write`：专注写作页（新日记）
- `/write/:id`：编辑已有日记（专注写作）
- `/recall`：回忆列表 + 最近卡
- `/recall/:id`：某个独立会话
- `/entries/:id`：单篇日记
- `/settings`：模型 / 联网 / 导出 / 删除

## 技术栈

- **后端**：FastAPI · Pydantic v2 · SQLAlchemy 2 · SQLite/FTS5 · 受控 JSON 工具循环 · SSE
- **前端**：React 19 · Vite · TypeScript · React Router · 原生 CSS（温暖、留白、聊天优先）
- **模型**：默认 `LLM_MODE=mock`（无 key 可跑）；`LLM_MODE=deepseek` 时聊天 / 时间解析 / 最近卡走 DeepSeek
- **联网**：智谱 Web Search（`search_std`），只取 snippet，不抓整页
- **评测**：自建 Python harness；CI 用合成 fixture + mock；live 由作者本地跑

## 快速开始

> 以下命令在 v2 合并后可用；当前 v1.1 仍可能显示旧回顾页。

```bash
# 1) 安装
make install

# 2) 可选：导入本地日记语料
#    data/local/diary 已 gitignore；首次启动自动导入一次（AUTO_SEED=true），清空后不会重新导入
make seed

# 3) 起后端（默认 8010；本机 8000 被其它服务占用）
make dev-api

# 4) 另一个终端起前端
make dev-web
# 打开 http://127.0.0.1:5173
```

前端生产构建：

```bash
make web-build
# 构建产物 frontend/dist 会由 FastAPI 在 / 静态托管
```

## 模型配置

```bash
# 如果还没有 .env.local，才复制；已有就只补变量，不要覆盖
cp .env.example .env.local
# 编辑 .env.local：
# LLM_MODE=deepseek
# DEEPSEEK_API_KEY=sk-...
```

- 无 key / `LLM_MODE=mock`：使用确定性 mock engine，方便本地演示与测试；**mock 结果不代表真实回答质量**。
- 有 key：对话回答、时间解析、最近卡都走 DeepSeek；仍受证据校验与安全规则约束。
- 日记不会提交到仓库；`.env.local` 已 gitignore。

## 智谱 Web Search（可选）

联网搜索只用于「我的日记和网上什么内容有关」这类问题；聊天模型仍是 DeepSeek，key 只在服务端。

```bash
# 一条命令完成：隐藏输入 → 粘贴 key → 写入 .env.local → 跑一条最小搜索
make zhipu-key

# 只验证，不写 key
make zhipu-check
```

- 获取 key：<https://bigmodel.cn/apikey/platform>
- 也可以直接编辑 `.env.local` 末尾的 `ZHIPU_API_KEY=` 行，把 key 粘贴在 `=` 后面；不要加引号、`Bearer` 或空格。改完运行 `make zhipu-check` 验证。
- `.env.local` 已 gitignore，并会被设为 `600`；**不要把 key 发到聊天 / PR / 截图**。
- 默认 `search_std`（官方价 0.01 元/次）；CI / mock 不需要 key。
- 输入框旁的开关叫「允许联网」（只表示许可）；每条助手回答下会显示本次是否使用联网、实际搜索词与结果数，或「无结果 / 失败 / 隐私检查拦下 / 本次未联网」，刷新页面后仍在。
- 没有 key 时联网开关自动禁用，应用其余功能可用。

## 常用命令

| 命令 | 作用 |
|---|---|
| `make lint` | 后端 ruff |
| `make test` | 后端 pytest |
| `make web-typecheck` | 前端 tsc |
| `make web-test` | 前端 Vitest |
| `make web-build` | 前端 build |
| `make e2e` | Playwright E2E（先 build，再起 8010） |
| `make eval-chat` | v2 mock：20 dev + 20 validation + 3/3 卡片，无网络 |
| `make eval-chat-test` | v2 test：30 + 6 卡；冻结后手动跑一次 |
| `make zhipu-key` | 隐藏输入写入智谱 key，并跑最小搜索测试 |
| `make zhipu-check` | 只验证智谱 key / 账户额度 |

> `make eval-chat` / `make eval-chat-test` 已实现；mock 只做 harness 冒烟。live Test 首次未通过，先修标签/指标再用新 holdout 复验。

## 评测

- **集合**：20 dev / 20 validation / 30 test 对话 + 3/3/6 张卡。Dev / Validation 用于迭代与 judge 校准；Test 冻结后只跑一次。
- **三层**：L1 确定性证据校验 → L2 盲评 LLM judge（Validation 8–12 条作者标签校准）→ L3 作者对 Test 30+6 盲评一次（除校准标签外）。
- **Test 30 条**平均每类 3 条：报整体指标与样本量，不报分类精确率；要分类报告就 Test 40。
- **真实语料**只在本地跑，case 文件 gitignored；仓库只提交合成 fixture 和聚合指标。
- **当前不要声称评测通过**：首次 live Test 30+6 有 1 个 error 和 range / 指标诊断失败；先修 case 标签 / 指标，再用新 holdout 复验。v1 旧评测 harness 已移除；旧数字只作历史，不再是验收口径。
- 2026-12-16 首轮真实语料 20 条人评：warmth 3.7、specificity 4.95、honesty 4.95、willingness 3.7；已按总备注补回答温度。2026-12-17 复评：warmth 4.70、specificity 5.00、honesty 5.00、willingness 4.75，四维 ≥4 均为 20/20，达到目标。
- 2026-12-17 卡片：首轮 7 张 relevance 5.00、specificity 4.14、warmth 2.71、click_intent 1.14；v3 的 6 张 warmth 3.67、specificity 5.00、click_intent 1.50。第二轮反馈：v3 追问变成事实查问，没意义；已改 v4（情感邀请：温柔评价 / 看见努力 / 安慰，仍依据日记）；6 张新卡作者评：relevance / specificity 5.00、warmth 4.50、click_intent 4.50，均 ≥4。
- 2026-12-17 联网：3 条旧样例作者确认格式，warmth 4.67、其余 5.00；已扩到 7 条（隐含联网、隐私改写、不拿网页补空白、多轮），7 条 live L1 全过、正文无 URL、query 泄露 0；新增 4 条作者评 warmth 4.75、其余 5.00。合成 Test 6 张卡的 L1 只证明结构 / 同步。
- 2026-12-17 卡片点击闭环：修后 3 轮 18 次，18/18 收到卡片范围提示且范围非空，17/18 有证据；作者评（第 1 轮 6 条）：warmth 4.83、specificity 5.00、honesty 5.00、willingness 5.00，6/6 都「接住」。该 1/18 证据门禁兜底随后用「最多 2 次 repair + 具体错误提示」加固；复跑 18/18 有证据（样本小，不等于已证明概率归零）。
- 2026-12-17 卡片边界：删除 12-12 / 同时更新 12-08+12-12 / 只有 6-01 一篇 / 补写 11-16 兜底四场景，证据全部逐字且在卡范围内；作者评 relevance 5.00、specificity 4.75、warmth 5.00、click_intent 4.75，4/4 边界成立。
- 详见 [`eval/README.md`](eval/README.md) 和 [PRD §8](docs/PRD.md)。

## 目录（v2 目标）

```text
backend/app/
  api/            entries, conversations, recent_card, system
  chat/           time_range, context, evidence, prompts, pipeline
  cards/          recent card generator
  services/       diary, web_search
backend/tests/    chat / evidence / time / card / API tests
frontend/src/     pages, components, hooks, api
eval/             v2 chat harness + synthetic fixture
data/local/       local diary corpus (gitignored)
docs/             PRD, v2 design, v2 plan, PR guide
```

## 隐私

- 单人、本地；日记语料只在 `data/local/`，不提交、不部署、不截图。
- 仓库里的 `data/sample/`、`eval/chat_fixture.json` 与测试 fixture 都是纯虚构内容，不是真实日记的改写；真实日记、对话、最近卡与真实故事线只留在本机未提交的 `logsight.db` / `data/local/`。
- DeepSeek / 智谱 key 只在服务端 `.env.local`；浏览器端不出现。
- 联网查询不含日记原文、姓名、日期；有 n-gram 护栏，UI 显示实际 query。
- 不接外部 analytics；不做公开 demo。
- 不做心理诊断、道德评判、命运预测；证据不足会温柔说明，而不是补猜。
- Logsight 不是心理治疗或危机干预服务；出现危机信号时会鼓励联系现实中的专业帮助。

## 项目状态

- v1.1 已合入 `main`；v2 也已通过 PR #5 → #6 → #7 合入 `main`（2026-12-17），后续 PR #9（证据门禁 repair）与 PR #10（v1 清理）已合入。不声称正式 Test 验收通过。
- 已完成个人真实语料首轮与温度复评；卡片 v4、联网 7 条、点击闭环、卡片边界都已复评，均达到目标。证据门禁已加固为最多 2 次 repair；复跑 18/18 有证据。仍是迭代抽检，没有新冻结 Test。
- 面试里如实说明：N=1、合成语料、同家族 judge、离线评测、无发布后数据，不报没有口径的「准确率」。
