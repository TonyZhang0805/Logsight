# 2026-12-17 三份人评后的优化：卡片温度 / 追问可答 / 联网分区

日期：2026-12-17
状态：第一轮 v3 已实现并由作者复评（卡片 warmth 3.67 / click_intent 1.50）；「追问事实化」被否，第二轮改 v4，见 [卡片情绪邀请与联网扩样](2026-12-17-card-invitations-and-web-expansion-design.md)
关联：[2026-12-16 人评反馈设计](2026-12-16-recall-warmth-and-web-visibility-design.md) · [PRD](../../PRD.md) · [eval 说明](../../../eval/README.md)

## 1. 人评结果

2026-12-17 作者填完三份本地人评表（`data/local/eval/`，gitignored）：

| 表 | 样本 | 结果 | 备注 |
|---|---:|---|---|
| 回答温度复评 `test-review-warmth-v2.md` | 20 条对话 | warmth 4.70、specificity 5.00、honesty 5.00、willingness 4.75；四个维度 ≥4 均为 20/20 | 达到目标，无需再改回答 prompt |
| 真实卡片 `card-review.md` | 7 张历史卡 | relevance 5.00、specificity 4.14、warmth 2.71、click_intent 1.14 | 两个问题：温度不够；suggestions 与日记无关联、点了回答不了 |
| 联网搜索 `test-review-web.md` | 3 条 | warmth 4.67、specificity 5.00、honesty 5.00、willingness 5.00 | 仅一个反馈：样例 02 的参考链接和日记内容混在一起 |

对照首轮：warmth 3.70 → 4.70、willingness 3.70 → 4.75；说明回答 prompt 的情绪价值动作有效。这是 20 条真实语料的作者复评，不是合成 Test 验收。

## 2. 本轮目标

1. **最近卡温度**：把卡片的温柔从「分析准确」提升到「有一句真正接住 / 肯定 / 暖心提醒」，达到与对话一致的情绪价值标准；仍遵守证据、无诊断、不撒娇的边界。
2. **卡片追问可回答**：2–3 个 suggestion 必须能由输入日记直接回答；禁止问日记没写的未来计划、假设、未记录的心理活动或建议。直接对应作者「点了 AI 都会回答日记里没提到」的反馈。
3. **联网来源分区**：网页信息另起段落、明确标为网上资料；正文不贴 URL、不把网页内容和日记句揉在一起；来源继续由界面 `网上资料` 区负责展示。
4. **用真实语料验证**：用新 prompt 从真实日记生成一组新卡片供作者复评；联网用新 prompt 复跑并确认不再出现正文链接。

## 3. 方案

### 3.1 卡片 prompt（`backend/app/cards/prompts.py`、`backend/app/engine.py`）

- 新增/明确温度要求：在具体观察之后留一句真正的回应（承认累/难、肯定具体选择、给轻的提醒）；贴细节、不空喊加油、不用亲昵昵称、不诊断、不承诺结果、不写建议清单。
- 改写 suggestions 要求：每条必须能由上文日记直接回答；优先日期、人物、事件、细节或原话；禁止未来计划、假设、未写出的心理活动、「为什么 / 展开说说 / 最近怎么样」这类空泛问题；不要都围绕同一个细节。
- 在 `DeepSeekEngine.card` 的末尾约束里同步加一句「suggestions 必须能由日记回答」，避免旧摘要把它冲掉。
- 无 schema / API / 状态码变化。`RecentCard.prompt_version` 从 `v2-card` 升为 `v3-card`，可审计。
- 不新增第二个模型校验；先观察 prompt 改动是否真的改善 suggestions。后续如仍有不可回答的问题，再评估锚点字段/校验（本轮不预做）。
- 不改 fallback cards；它们只在生成失败时出现，本轮观察对象是正常生成卡。

### 3.2 联网 prompt（`backend/app/chat/prompts.py` 的 `WEB_ALLOWED_PROMPT`）

- 新增明确格式：
  - 先回答日记部分（有相关日记时），再另起一段以「网上资料里提到……」说网页内容；
  - 正文中不要贴 URL / Markdown 链接，不要「参考：https://…」；来源由界面 `网上资料` 区展示；
  - 不要把网页内容与日记内容写在同一句 / 同一段里。
- 保留原有：只用 snippet、只引用搜索结果中出现过的 URL、没有结果就说没查到；这些 URL 只能进 `web_sources`（由提取器按实际搜索 URL 过滤），不在正文里。
- 不改后端/前端可见性逻辑，不改数据库。

### 3.3 验证与本地复评

- 单测：`test_recent_card` 断言 prompt 含温度 + 追问可答要求、生成卡 `prompt_version=v3-card`；`TestChatPrompt` 断言联网 prompt 含「正文不要贴 URL」「另起一段」等分区要求。
- 卡片：不改真实 DB。用真实 DB 的临时副本 + 当前真实日记内容，把一条真实日记的 `updated_at` 推到上一张卡之后并 bump revision，用真实 DeepSeek 生成一张「如果这一天刚被更新」的复测卡（内容未改、非作者真实新写）。6 条不同日期（12-12、12-08、12-06、11-27、11-25、11-16）各生成一张；写 `data/local/eval/card-review-v2.md` 供作者复评。已在旧 7 张表里保留基线评分。
- 联网：用 `local_web_cases.json` 3 条以新 prompt 复跑（DeepSeek + 智谱）；检查 `web_leak_violations=0`、来源有效、正文不含 URL、边界未联网。旧 `test-review-web.md` 的评分保留，不覆盖。新结果写本地 `web-review-v2-report.md` / `test-review-web-v2.md` 供抽查；不把旧评分直接当作新版本分数。
- 回归：`make lint`、`make test`、`eval/test_chat_metrics.py`、`make eval-chat` mock；不跑合成 Test 30+6。
- 不提交 `data/local/`、真实回答或来源；本轮只改 prompt / eval / docs，不改 API、数据库与前端。

## 4. 不做 / 待讨论

- 不在本轮直接扩本人评用例数量。卡片与联网人评要不要加、加多少，按作者讨论结果另开一轮：卡片优先级最高的是补「补记旧日期 / 删除 / 多条更新 / 稀疏 / fallback」；联网优先级最高的是隐含触发、不能拿网页补日记、隐私改写、多轮。
- 不改合成 Test 30（冻结），不新增 judge / rubric，不将作者分与 L2 混用。
- 不自动改写/删除已生成的卡片记录；它们只在日记 revision 变化时按新 prompt 重新生成。

## 5. 风险

- 为求暖而变长或空夸：用「贴细节、不空喊、加暖不删证据」约束；卡片仍 2–4 句。
- suggestion 仍可能不可答：prompt 约束不是硬校验；必须拿到新样卡人工检查，若仍差，下一轮再加锚点/校验。不得以「prompt 已改」当已验证。
- 联网 prompt 改动可能影响来源引用行为：复跑验证原 L1 不退化、来源留 `web_sources`、无正文链接。若模型仍正文贴 URL，再考虑后端过滤或二次修复。

## 6. 实现结果（2026-12-17）

- `build_card_prompt` 已补温度与追问可答规则，`DeepSeekEngine.card` 的末尾约束同步；生成的卡片 `prompt_version=v3-card`。`test_recent_card`、`TestChatPrompt` 增加断言，后端 183 tests 通过。
- 真实副本生成 6 张新卡（12-12、12-08、12-06、11-27、11-25、11-16），`prompt_version` 都是 `v3-card`，证据 2–3 条且均可在原文找到，range 为对应日期。18 个 suggestion 抽查都有日记中已写到的具体事实；新卡在 `data/local/eval/card-review-v2.md` 等待作者复评。**未修改真实 DB；日记正文未改**。
- 联网 prompt 复跑 3 条真实语料：0 error，证据 / 日期 / 必引 / 范围 / 来源 / 泄露全部达标；3 条回答正文都没有 `http(s)://` URL，没有「参考：…」；边界样例仍未联网。新回答与来源在 `data/local/eval/test-review-web-v2.md`。
- 旧的回答温度复评、卡片基线、联网评分保留，原四份/样表没有被覆盖。上述都是本地结果，合成 Test 30+6 未重跑，不称为 Test 验收通过。
