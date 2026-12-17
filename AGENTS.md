# AGENTS.md — Logsight

单人使用的 AI 日记 Web 应用。日记是原料；v2 的产品价值在对话式回忆：AI 只依据日记回答，温柔、具体、能回到原文，并在日记更新时生成一张最近卡。

## 背景与目标（长期有效）
- 用户只有作者一人（N=1）；先做 Web，移动端以后再议。
- 日记数据：作者口述 2026-06 至今的真实经历故事线，经生成管线产出完整日记语料，作为开发、评测、演示的数据底座。
- 双重目标：真实自用 + 作者求职「AI 产品经理实习」的简历项目。产品判断、Agent 架构、评测闭环与代码同等重要。

## 当前阶段
- v2 设计 / PRD / 计划已批准；核心实现、专注写作 / 编辑草稿 / 日期冲突、作者人评反馈（PR #5 → #6 → #7，合并提交 `5aa6b0a`）已于 2026-12-17 合入 `main`；随后证据门禁 repair（PR #9）与 v1 死代码清理（PR #10）合入，功能分支已删。后续从 `main` 开分支。后端 226 测试、前端 Vitest 60、E2E 6、mock eval 通过。
- 日记写作：列表内联 composer 与 `/write` 专注写作页共享同一份新日记草稿（日期 + 正文）；输入停顿约 600ms 自动保存到服务端 `drafts` 单例表 + 本机 localStorage；切页 / 刷新 / 停止应用重启后恢复；保存日记时同事务清除草稿，草稿不触发最近卡。设计见 `docs/superpowers/specs/2026-12-09-focus-writing-drafts-design.md`。
- 编辑已有日记：列表「编辑」/ 原文页进入 `/write/:entryId`（同一 `WritingDesk`，日期固定）；`entry_drafts` 按 entry 保存未保存修改，自动保存到服务端 + localStorage；未保存时原文与列表不变，原文页提示继续编辑；`PATCH` 成功同事务清除编辑草稿，`base_content_hash` 防迟到 autosave。
- 日期冲突：新写日记选择已有日记的日期时弹窗「YYYY-MM-DD 已有日记」，可退出或进入当天编辑；草稿日期在确认空闲前不变；保存 409 也走同一弹窗。
- v2 取代 v1 的回顾 / 五维 / 报告 / diff / 反馈；旧 `/reviews`、`/insights`、`/ask` 与对应 eval 已退役。M1 不再需要人评。
- v1.1 PR #4 已作为基线合入 `main`（commit 2e8057c）。
- v2 上下文策略 C（预算内全量 + 超预算摘要/检索）、会话独立、最近卡全局实时、时间策略 C、联网用智谱 Web Search。
- 日记列表分页 10 篇/页（首页/上一页/下一页/末页/页码跳转），预览最多 5 行，超出省略；点单篇看完整。
- 聊天为真 token 草稿流式：`draft` / `token` 先出，证据门禁通过 `replace` 为最终文本；失败 `retract` + repair / 兜底；草稿不落库；界面不显示「草稿 · 核对中」或 `checking` 状态（2026-12-17 起）。
- 2026-12-17 聊天流式呈现：`useChatAutoScroll` 在用户接近页面底部时跟随生成滚到底部（发送 / 加载也会重新跟随），上翻后不抢滚动；只有用户实际向下滚回底部才恢复（内容变短导致浏览器夹到底部不算），sticky 输入框不再遮住最新回答。证据门禁与 repair 不变，`checking` 状态不再发给前端；撤回文案为「刚才那句和日记原文没对上，我重新说。」。设计见 `docs/superpowers/specs/2026-12-17-chat-streaming-ux-design.md`。本次后端 226、Vitest 60、E2E 6 通过。
- 回答温度（2026-12-16）：按真实语料作者人评总备注，system prompt 新增 `【情绪价值】`：情绪 / 努力信号要有具体接住 + 一句轻的肯定 / 鼓励 / 提醒；心疼但不撒娇（不用「亲亲」「抱抱」），加暖不删事实 / evidence。设计见 `docs/superpowers/specs/2026-12-16-recall-warmth-and-web-visibility-design.md`。
- 联网可见性（2026-12-16）：每条助手消息持久显示联网状态（本次未联网 / 已联网搜索 query + 来源数 / 无结果 / 失败 / 隐私拦截 / 未开启 / 未配置），输入框开关叫「允许联网」；状态在 `messages.web_searches_json`（旧消息 null；新消息 `[]` 表示确认未用）。被 8 字护栏拦下的 query 不保存、不显示。既有本地库没有 `alembic_version`，`init_db` 启动时会补这列；新库 / 迁移链仍走 Alembic。
- v2 评测：20 dev / 20 validation / 30 test + 3/3/6 卡；harness 与 mock 已跑通。首次 live Test 30+6 未通过（指标 bug / 1 error / range 标签）；修正后新 10-case holdout + 2 卡 L1 全绿（0 error，见 `eval/results/2026-12-07-chat-holdout-live.md`）。原 Test 30 未重跑；不能声称 Test 验收通过。
- 作者人评样例只用真实本地日记（`data/local/eval/test-review.md`，20 条，2026-12-15 生成；gitignored），合成 fixture 的 Test 30 仅用于 CI / L1 回归，不再作为作者人评；旧合成人评表归档为 `test-review.synthetic.md`。准备工作修了同月简写日期区间与失败 range 吞月份点两个时间解析 bug，并补了空日期 prompt 规则（`10月16日到19日`、`11月28日没有日记`）。
- 2026-12-16 首轮真实人评完成（20 条）：warmth 3.7（11/20 ≥4）、specificity 4.95、honesty 4.95、willingness 3.7（12/20 ≥4）；总备注是事实清楚但缺情绪价值。2026-12-17 温度复评：warmth 4.70、specificity 5.00、honesty 5.00、willingness 4.75，四维 ≥4 均为 20/20，达到目标（`data/local/eval/test-review-warmth-v2.md`）；不是正式 Test 验收。
- 2026-12-17 卡片：旧 7 张（relevance 5.00 / specificity 4.14 / warmth 2.71 / click_intent 1.14）指出温度不足 + 追问事实化；v3 的 6 张复评 warmth 3.67 / click_intent 1.50，总备注：追问都变成日记事实查问，应改成能引出情绪价值 / 温柔评价的邀请。已改 `v4-card`（观察用一句真心话收束；suggestions 为能引出温柔评价 / 安慰的情感邀请，必须依据日记，不问事实 / 未来 / 假设）；作者已评 `card-review-v3.md`：relevance / specificity 5.00、warmth 4.50、click_intent 4.50，6 张四维均 ≥4；总备注基本认可。现有合成 Test 6 张的 L1 只证明证据 / 同步结构。
- 2026-12-17 卡片点击闭环：`POST /api/conversations/{id}/messages` 可带 `source_card_id`；只有它是当前 `RecentCard` 且正文逐字等于该卡 suggestion 时，才把 `range_json` 当作 `anchor`/`ambiguous` 时间解析的提示（`ChatPipeline.run(..., source_card_id=...)` → `resolve_time(..., card_range=...)`）。`ranges=[] + clarify` 直接保存一条 `clarify` 助手消息，不调用回答模型；证据门禁未改。修后 3 轮 18 次：18/18 收到非空范围提示、范围非空且含卡片日期；17/18 有证据，1 次门禁 refusal，0 error、0 联网（该次兜底后由 evidence repair 收口处理）。设计见 `docs/superpowers/specs/2026-12-17-card-suggestion-time-anchor-design.md`；本地表 `data/local/eval/card-clickthrough-review-v2.md` 作者已评：warmth 4.83、specificity 5.00、honesty 5.00、willingness 5.00，6/6 都「接住」（不是正式 Test）。
- 2026-12-17 证据门禁 repair 收口：`MAX_EVIDENCE_REPAIRS=2`（最多 2 次 repair，仍全部失败才 refusal）；`EvidenceError.detail` 把 unsupported date / 错误 entry_id / 证据条数带回 repair prompt（用户不可见；日志只记 reason）。设计 `docs/superpowers/specs/2026-12-17-evidence-gate-repair-design.md`。同一组 6 条再跑 3 轮 18 次：18/18 有证据、0 兜底（0 error/0 联网；本轮没有触发 repair，不能证明概率，单测覆盖 recover/fallback）。后端测试 193。
- 2026-12-17 v1 清理：删除 `backend/app/evidence.py`、`versioning.py`；移除 engine 的旧 review/ask 方法、旧 schema、旧 v1 eval harness（run/live/metrics/judge/cases/metrics tests）与 `make eval-dev/final`；`ReviewEngine` 协议改名 `ChatEngine`。保留旧表模型（`/api/data` 仍需清旧库）、迁移、匿名 `data/sample` 和 2026-12-05 旧结果。后端 193 测试、Vitest 26、E2E 6、mock eval 40+6 通过。
- 2026-12-17 新日记默认日期：`GET /api/entries/available-date` 在无草稿/保存后 `clearDraft()` 时取「今天空闲→今天；今天有日记→最近空闲过去日期」；已有草稿/手动选的日期不覆盖。`DraftContext` 只在无草稿时应用，后端按 Asia/Hong_Kong，`no-store`。设计 `docs/superpowers/specs/2026-12-17-new-entry-default-date-design.md`。后端 207、Vitest 40 通过。
- 2026-12-17 日记日期不能选未来：列表 / `/write` 日期输入 `max=todayLocal()`，`useDateGuard` 拦截并提示；`POST /api/entries`、`PUT /api/draft` 对未来日期返回 422（`today_hk()`，Asia/Hong_Kong）。设计 `docs/superpowers/specs/2026-12-17-no-future-diary-dates-design.md`。后端 209、Vitest 42 通过。
- 2026-12-17 两侧 bug audit：修复删除全部后重启 seed 复活（`AppMeta` marker）、空日记旧卡/无限 generating、启动清 `generating_revision` 锁、时间解析丢年份、>40 篇编辑旧日期被忽略；前端修复保存中可继续输入导致新内容被清、删除全部不清本地草稿、最近卡轮询无上限/错误藏成空态、离开聊天不 abort SSE、超长消息 422 与输入丢失。设计 `docs/superpowers/specs/2026-12-17-audit-bugfixes-design.md`。后端 203、Vitest 37、E2E 6、mock eval 通过。
- 2026-12-17 第二轮 bug audit（后端）：清空全部与在途最近卡的竞态改为保留 `DiaryMeta`、单调 revision + 模型返回后原子复核；revision 原子自增、空库建档 / 同日并发创建不再 500；最近卡 evidence 必须在 `range_json` 内；迟到 autosave 不再写回草稿（`PUT /api/draft` 409，`GET /api/draft` 按日期清）；时间区间继承年份并修跨年 / 中文日期；证据门禁允许问题无年日期在答案补年；seed 变更 bump revision；搜索日期过滤先于 FTS limit；会话 / 消息 / 卡时间补 UTC offset。设计 `docs/superpowers/specs/2026-12-17-second-backend-audit-design.md`。复核补了旧 target 不得抢当前生成锁、无年问题只能接受 evidence 年份或 `now` 推断年。后端 226、Vitest 42、E2E 6、mock eval 通过。
- 2026-12-17 第二轮 bug audit（前端）：`DraftContext` 加 epoch，迟到 GET / autosave 响应不覆盖 `clearDraft()` 后的空状态；保存 / 删除全部前 `settleAutosave()` 暂停并等待在途 autosave，失败恢复；保存中返回后由 `location.key` 触发 Journal / Entry 重载并恢复「已保存」flash；`Composer` 忽略 IME composing 的 Enter；ChatPage 切 id 重置状态并丢弃旧详情（失败收尾也按 id / 发送序号守卫）；Journal 搜索 / useRecentCard 刷新加请求序号；成功保存 / 继续输入后清未来日期提示。设计 `docs/superpowers/specs/2026-12-17-second-frontend-audit-design.md`。后端 226、Vitest 55、E2E 6。
- 2026-12-17 公开前隐私清理：把测试、`data/sample` 和文档中从真实日记 / 故事线改写的内容替换为纯虚构样例，并去掉城市 / 姓名等标识；公开用的干净仓库仅保留 2026-12-17 之后的新快照历史，旧历史留在 private 归档仓库，旧 PR 不进新仓库。以后真实内容只允许留在本机未跟踪的 `logsight.db` / `data/local/`。
- 2026-12-17 卡片边界复测：`CardGenerator` 模型校验失败时兜底改用 `changed[-1]`（原来取全局最新 `entries_asc[-1]`，补写旧日期时会 evidence 出 range），设计见 `docs/superpowers/specs/2026-12-17-card-fallback-range-design.md`。真实副本 4 场景（删除 12-12 / 同时更新 12-08+12-12 / 只有 6-01 一篇 / 补写 11-16 强制兜底）均 evidence 在卡范围内、逐字；删除未引用已删内容。本地表 `data/local/eval/card-boundary-review.md` 作者已评：relevance 5.00、specificity 4.75、warmth 5.00、click_intent 4.75，4/4 边界成立；补旧日期正常卡已有 v4 六张覆盖。
- 2026-12-17 联网：3 条旧样例作者确认格式可以；扩到 7 条（+隐含触发、隐私改写、不用网页补 11-28 空白、多轮）。live 发现隐私 query 曾带入「手抖 / 激光笔」等个人细节，已收紧为公开主题词并加入「不能补个人日记空白」；7 条最终 0 error、L1 全过、query 泄露 0、正文无 URL、空白日期不联网。新 4 条 -> `test-review-web-expansion.md` 作者已评：warmth 4.75、其余 5.00；`test-review-web-v2.md` 保留。`eval/chat_run.py` 支持可选 `allow_web`（缺省回退 `web_required`），`--judge-input` 带 `web_sources` / `search_queries` / `web_searches`。fallback 的「全部日记的日记里」小 bug 已修，补单测。

## 工作流（用户明确要求）
- 顺序：需求讨论 → 设计文档 → 用户批准 → 实施计划 → 编码。
- 设计文档放 `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md`，随代码提交。
- 产品需求文档放 `docs/PRD.md`；PRD 与设计文档的口径必须一致。
- 开发计划：v2 在 `docs/superpowers/plans/2026-12-07-chat-recall-v2.md`；v1 计划 `docs/superpowers/plans/2026-12-04-logsight-v1.md` 仅作历史。PR 规范：`docs/PR_GUIDE.md`；PR 模板：`.github/pull_request_template.md`。
- Git：`main` 为主分支；除仓库初始提交外，所有改动走 `feat/*` / `fix/*` / `docs/*` / `chore/*` 等分支 + PR，不直接 push main；细节见 `docs/PR_GUIDE.md`。
- 提交信息用 Conventional Commits（feat / fix / docs / refactor / chore / test）。
- PR 描述写清：改了什么、为什么、怎么验证；合并前跑通相关检查。

## 数据与隐私（硬约束）
- 真实日记、真实故事线原文、身份信息不得进入版本库或示例数据；测试 fixture、`data/sample` 与其他示例必须另行纯虚构，禁止从真实日记摘录或改写。
- 生成的日记语料只放 `data/local/`（已 gitignore）；仓库只保留格式说明、生成脚本与匿名样例。
- 生成日记只补日常细节，不新增重大事件、人物、地点或日期；保持“当时不知道后来”的视角；每篇 100-200 字。
- 作者本地租房，具体位置只留在本地 `data/local/`，不进入公开仓库。
- API Key 只放 `.env.local`（已 gitignore）；模型调用一律走服务端，浏览器端不出现密钥。
- 草稿只在本机：服务端 SQLite 的 `drafts` / `entry_drafts` 表 + 浏览器 localStorage；不进入导出、不参与最近卡、不上传第三方。
- 联网搜索用智谱 Web Search：key 同放 `.env.local`，用 `make zhipu-key` 写入（隐藏输入）、`make zhipu-check` 验证；搜索查询不得包含日记原文、姓名或可识别细节。
- 用作者提供的真实经历生成日记时，严格遵循其时间线；不编造冲突的事件/人物/日期，缺细节先问。

## 代码与文档
- v2 结构：`backend/app`（api/chat/cards/services；FastAPI；SQLite）；旧 review 路由/UI 已下掉；v1 engine/schema 死代码已于 2026-12-17 清理（见 `docs/superpowers/specs/2026-12-17-v1-dead-code-cleanup-design.md`）。
- 草稿：后端 `backend/app/api/draft.py` + `drafts` 表（新日记）；编辑草稿在 `entries.py` + `entry_drafts` 表；前端 `frontend/src/state/DraftContext.tsx`（新日记，Provider 在路由之上）、`hooks/useEntryDraft.ts`（编辑）、`hooks/useDateGuard.ts` + `components/DateConflictDialog.tsx`（日期冲突）、`components/WritingDesk.tsx`（两种写作共用布局）；`/write` 与 `/write/:entryId` 用 focused shell 隐藏全局导航。
- 前端：`frontend/src`（React 19 + Vite + TS；pages / components / hooks / api）；v2 目标路由 `/recall`、`/recall/:id`、`/entries/:id`，写作路由 `/write`、`/write/:entryId`。
- 评测：`eval/`；`make eval-chat`（20 dev + 20 validation + 3/3 卡，mock）和 `make eval-chat-test`（30 + 6 卡，冻结后手动跑一次）已实现；v1 旧评测 harness 已移除。真实语料验收只在本地跑。
- 命令：`make install` / `dev-api`（8010）/ `dev-web` / `lint` / `test` / `web-typecheck` / `web-test` / `web-build` / `e2e` / `migrate` / `zhipu-key` / `zhipu-check` / `eval-chat` / `eval-chat-test`。
- 本机 8000 被其它服务占用，API 用 **8010**；Vite proxy 已指向 8010。

## 边界
- 不修改 `~/Desktop/本地求职资料` 下的求职资料，只读参考。
- 不把课程 PDF、面经、简历等第三方/个人资料放进仓库。

维护：当上面的命令、结构或约定发生变化时，顺手更新本文件；拿不准的不要写。
