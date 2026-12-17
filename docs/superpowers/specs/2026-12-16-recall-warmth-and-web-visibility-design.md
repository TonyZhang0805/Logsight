# 回应作者人评：回答更暖 + 联网可见 + 真实卡片人评

日期：2026-12-16
状态：作者已确认（语气取「心疼但不撒娇」）；已实现、验证完成；作者已复评（2026-12-17，见 [后续优化设计](2026-12-17-card-warmth-and-web-link-separation-design.md)）
关联：[PRD](../../PRD.md) · [v2 对话与评测设计](2026-12-07-chat-recall-design.md) · [eval 说明](../../../eval/README.md)

## 1. 背景与证据

作者对 20 条真实日记语料回答做了 L3 人评（`data/local/eval/test-review.md`，本地文件）。分数：

| 维度 | 均分 | 4–5 分占比 | 目标 |
|---|---:|---:|---:|
| warmth | 3.7 | 11/20（55%） | ≥80% |
| specificity | 4.95 | 20/20 | ≥80% |
| honesty | 4.95 | 20/20 | ≥80% |
| willingness | 3.7 | 12/20（60%） | ≥70% |

总备注（转述）：事实总体清楚，但情绪价值不足；应在适当时有安慰 / 鼓励 / 暖心提醒，语气要温柔。

结论：事实与证据不是本轮短板；问题是模型把回答停在「查到了 / 说清楚」，缺少一个明确的情绪回应动作。作者选了「心疼但不撒娇」的尺度：更暖、更具体，但不使用「亲亲 / 抱抱」等亲昵称呼或撒娇口吻。

## 2. 目标

1. **回答温度**：在事实相关回答的基础上，对显露出的努力、受挫、疲惫、委屈、孤独、焦虑、失去、成就或坚持，给出一句具体的接住和一句轻的肯定 / 鼓励 / 暖心提醒，而不是事实流水账或空泛的「加油」。
2. **联网是否发生**：每条助手回答在界面上能看出本次是否联网、搜索了什么、成功 / 无结果 / 失败 / 被隐私护栏拦下；页面刷新后仍能看出。复用已有 `网上资料` 来源列表。
3. **真实卡片人评**：把真实语料中实际生成过的最近卡整理成作者可评的本地样例，写清已有标准；不改卡片提示词，不将合成 Test 当作者人评。
4. **联网性能补测**：给出智谱 Web Search 的独立延迟与端到端联网延迟数据，明确样本量、边界和无法外推的点。

## 3. 非目标

- 不改证据门禁、时间解析、上下文策略或安全规则；不在无证据时为了安慰编造经历 / 进步。
- 不增加新的联网搜索能力，不改变搜索供应商，不在浏览器暴露 key。
- 不增加卡片 LLM judge、不调整卡片 rubric / 阈值；先补齐真实人评。
- 不重跑、不声称通过合成 Test 30+6 或作者正式验收；正式 Test 仍冻结。
- 不保存 / 展示被隐私护栏拦下的查询原文。

## 4. 方案与取舍

### 4.1 回答温度：改 system prompt（选定）

- **A. Prompt 层加「情绪价值」动作（选定）**：不增加模型调用，不增加延迟，证据门禁不变。直接把「先接住具体感受 → 一句肯定 / 鼓励 / 暖心提醒」写成规则，并给正面示例与边界。
- B. 生成后再调一次模型专门「加温度」：更可控，但每次多一次调用、更长延迟和成本，还可能加进证据之外的内容或再次触发门禁。放弃。
- C. 前端拼暖心话：不是针对那句话 / 那篇日记的回应，容易变成套话，且会绕过模型的事实边界。放弃。

具体规则（`PERSONA_PROMPT` 新增 `【情绪价值】`）：

- 事实回答完不要停在流水账或分析上。出现情绪 / 努力信号时，要有一句具体的回应（把当时的难或努力说出来）和一句轻的肯定、鼓励或可做到的小提醒。
- 回应贴着具体细节，不空喊「加油」「你很棒」，不强行正能量，不每段都安慰；纯事实、无情绪信号的问题可以温柔收尾，不必强行抒情。
- 不用「亲亲」「抱抱」这类昵称或撒娇口吻；不说「你应该」；不评判人格；不承诺「一定会好起来」；不诊断；不替代专业帮助。
- 情绪重时先接住；最多一个轻追问；安慰也要守证据规则。
- 保持默认 2–5 段 / 120–350 字，把话说暖而不是把回答拉长。
- 加暖是加法：不为了安慰 / 控制长度而删事实、细节和对应的 evidence。第一遍 live 复跑后 L2 judge 旁证发现 specificity 有轻微下滑，因此把这条补进 prompt 并重跑；第二遍 specificity 回到 4.8（未校准 L2，仅 triage）。

### 4.2 联网可见性：持久化搜索轨迹（选定）

现状：

- 输入框的「联网查公开资料」勾选是**允许**联网，不是这次用了。
- 生成中调用搜索时会短暂显示状态；结束后只有成功返回来源才出现「网上资料」。
- 无结果 / 失败 / 被护栏拦下没有痕迹；刷新后更看不出来；PRD 要求的实际 query 未显示。

选项：

- **A. 每条消息持久化结构化搜索轨迹（选定）**：新增 `messages.web_searches_json`，保存查询词（仅已通过隐私检查并实际发往供应商的）、状态、结果数；前端在每条助手消息下显示，刷新仍在。
- B. 只在前端流式时显示状态：刷新后消失，无法核对「这条用没用」；放弃。
- C. 只用来源列表推断：失败 / 无结果 / 被拦 / 未使用无法区分；放弃。

数据结构：`WebSearchRecord`，`web_searches`（`MessageRead`）：

```json
{
  "query": "AI 产品经理 岗位要求",   // 仅实际发出的查询保留；其余为 null
  "status": "ok",                     // ok | no_results | failed | blocked | disabled | unavailable | invalid
  "result_count": 5
}
```

- `messages.web_searches_json` 可空：老消息为 `null`（未知，不显示「未联网」）；新助手消息写入 `[]` 表示确认未使用；用户消息不写。
- 只有通过 8 字 n-gram 护栏的查询才发送并记录 `query`；`blocked` / `invalid` / `disabled` / `unavailable` 不保存 / 不显示 query 原文。
- `status` 语义：
  - `ok`：已联网并返回结果（`result_count` 条）；
  - `no_results`：已联网但没返回结果；
  - `failed`：已发出，但超时 / 供应商错误；
  - `blocked`：查询含日记细节，被护栏拦下，未发出；
  - `invalid`：空 / 过长等无效查询，未发出；
  - `disabled`：这次未允许联网；
  - `unavailable`：未配置可用搜索供应商。
- 前端：
  - 输入框开关文案改为「允许联网」，表示许可，不代表本次使用。
  - 每条助手消息下显示一行小型联网说明：`本次未联网` / `已联网搜索「…」 · N 条资料` / `联网搜索无结果` / `联网失败` / `隐私护栏拦下` 等；`网上资料` 来源列表保留。
  - `web_searches` 为 `null` 且无来源的历史消息不显示联网说明。
  - 生成中的状态改为「我在联网查公开资料」，让用户知道正在搜索。
- 迁移：为 `messages` 加一个可空 JSON 列；Alembic 全新库链路已做 upgrade → downgrade -1 → upgrade。历史本地库没有 `alembic_version`（表由 `create_all` 建），所以 `init_db` 启动时会检查并补这个列（`_ensure_web_search_column`）；已在真实库副本上验证。新建库和迁移链仍由 Alembic 管理。
- 隐私：轨迹只存本机 SQLite，不新增日志正文，不进入发往模型的上下文，不影响证据。已发出查询本身遵守既有护栏。

### 4.3 真实卡片人评

- 用当前本机已真实生成过、且证据仍能在日记里找到的最近卡，生成 `data/local/eval/card-review.md`（gitignored），逐张给出观察、suggestion、证据和时间范围；作者按既有标准打分（相关 / 具体 / 温柔 / 愿意点开，1–5）。历史快照单独标注，不混作当前卡。
- 不改 `card prompt` / 校验；若人评暴露问题再另开改动。
- 现有确定性标准（不是内容质量结论）：证据逐字有效、同 revision 不重复、更新后所有会话卡同步、不引用已删日记、范围包含预期变更。合成 Test 6 张的 L1 结果作为结构回归证据，不当真实内容人评。
- 明确 L2：目前没有卡片 judge；内容质量只由作者人评，不声称已通过。

### 4.4 联网性能补测

- **直接搜索**：连续 6 个公开 query（不含日记）测智谱 `search_std` 请求耗时。
- **端到端**：用 5 条公开信息 + 真实日记的本地性能 case 跑完整 pipeline（DeepSeek + 智谱），记录整体耗时；不是正式 Test，不写进验收结论。
- 已有读数：2026-12-16 直接搜索 6 次：1026–1343 ms，中位 1111 ms，每次 5 条结果。已有 live holdout（2026-12-07）整体 p95 12.58 s，但只有 1 条联网 case，不能单独当联网 p95。
- 报告写清样本量；p95 只对本次样本负责；不把直接搜索延迟当端到端延迟。

### 4.5 追加：真实语料联网人评样例

作者过完首轮 20 条后确认：原人评表 21 条 case 里 `web_required` 全为 false，既没有 query / 来源，也没有「网上资料」，因此作者体验层面尚未评审联网。联网此前只在合成 dev / validation / test / holdout 与 5 条本地性能 case 里，后者用合成 fixture，不能替代真实语料人评。

- 新增本地 `data/local/eval/local_web_cases.json` 3 条（gitignored）：2 条明确要求查公开资料（AI 产品经理岗位要求、小组展示 / 汇报技巧，分别以 11-25 与 11-27 的真实日记为锚点），1 条允许联网但只需回忆日记（11-27 展示感受，边界：不应调用 web）。
- eval runner 增加可选 `allow_web`：缺省回退 `web_required`，现有 case 行为不变；只在本地边界 case 写 `web_required: false, allow_web: true`。`CaseResult` 增加 `web_searches`；`--judge-input` 额外带 `web_sources` / `search_queries` / `web_searches`，用于生成作者可核对的表。
- live 3 条（DeepSeek + 智谱 `search_std`，`--now 2026-12-15`）：0 error；L1 全部通过；两条正常样例各返回 5 条来源；边界样例未产生搜索；`web_leak_violations=0`。实际 query 与来源见本地 `test-review-web.md`。
- 新评表 **独立**：不改 `test-review.md` / `test-review-warmth-v2.md` / `card-review.md`，不计入合成 Test 30+6，也不改 rubric。作者已在 2026-12-17 评分（warmth 4.67、其余 5.00），反馈是链接与日记混排；后续修复见 [2026-12-17 设计](2026-12-17-card-warmth-and-web-link-separation-design.md)。
- 仍未覆盖：搜索失败 / 超时 / 无结果 / 隐私拦截的降级由 mock 与单测覆盖，不冒充作者真实体验；本轮也不测并发。

## 5. 验证计划

- 后端：新增 prompt 断言；联网轨迹状态单元测试；pipeline 持久化断言；API 序列化断言；数据库迁移 upgrade → downgrade -1 → upgrade 在临时库验证。
- 前端：MessageList 测试各种轨迹状态 / 未联网 / 老消息不显示；Comprehensive typecheck / build；Playwright 现有流程 + 断言「本次未联网」。
- 评测：
  - `make eval-chat`（合成 dev/validation + 卡片，mock）；
  - 真实语料 21 条（20 条人评 + 11-28 空日期）live 复跑，生成本地 `test-review-warmth-v2.md`（含本次回答 / 证据 / 空白复评分 / 上次分数）；不在仓库提交问答；
  - 如使用 L2 judge，只作 triage，不称校准或 gate；
  - 5 条端到端联网性能 case 跑本地，写回本地 README。
- 不跑合成 Test 30+6（冻结）；不改 rubric。
- 检查 `git diff --name-only | grep -E '^data/local/'` 为空；不提交真实日记 / 回答。

## 5.1 验证结果（2026-12-16）

- 后端 `pytest` 182 passed；ruff 通过；前端 Vitest 25 passed；typecheck / build 通过；Playwright 6 passed。
- 合成 dev/validation + 卡片 `make eval-chat` mock 通过（不把 mock 当质量结论）。
- 合成 dev/validation live（40 + 6 卡，`--web zhipu`，`eval/results/2026-12-16-chat-dev-validation-live.md`）：0 error、卡片 L1 全过；但对话仍非全绿（4 个 must-cite miss、range_match 0.925、1 个 unexpected refusal、1 个 cross-session flag）。改 prompt 前基线也非全绿：range_match 同为 0.925、4 个 must-cite miss、critical 0.8919→0.9189、noncritical 0.75→0.5；cross-session flag 单条重跑未复现。dev/validation 是迭代集、不是 gate；这些遗留项不能当成通过。
- 真实语料 21 条 live 复跑（第二次，含加暖不删证据）：0 error，确定性 L1 全部达标；回答 p50 / p95 4.77 / 11.34s。
- 未校准 L2 judge 旁证（n=20，只作 triage）：warmth 3.95→4.35、specificity 4.7→4.8、honesty 4.15→4.15。
- 联网性能：6 次直接搜索中位 1111ms；5 条端到端 web case p50 9813ms、p95 13996ms（n=5，小样本）。
- 作者复评表 `data/local/eval/test-review-warmth-v2.md` 已填：warmth 4.70、specificity 5.00、honesty 5.00、willingness 4.75；真实卡片表 `data/local/eval/card-review.md` 已填：warmth 2.71、click_intent 1.14；后续修复见 2026-12-17 设计。仍不声称 Test 验收通过。

## 6. 风险与回滚

- 过度安慰 / 鸡汤化：规则要求贴细节、不空喊、不适当时不强行；若作者复评仍低或出现反驳，回到 prompt 调整，不牺牲诚实。
- 回答变长：保持 120–350 字上限；复评时抽看长度。
- 联网轨迹暴露被拦查询：只保存实际发出的 query，其余 null / 不展示；状态文案不回显。
- 迁移：可空列，降级只 drop 该列，不影响消息内容；升级前备份本机 DB（不提交）。
- 本 PR 可整体 revert；迁移 downgrade 后回到旧 schema。
