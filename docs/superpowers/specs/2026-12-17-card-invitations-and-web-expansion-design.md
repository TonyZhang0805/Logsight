# 2026-12-17 第二轮：卡片情绪邀请 + 联网扩样

日期：2026-12-17
状态：已实现；v4 卡片与新增 4 条联网人评均获作者复评（warmth 4.50 / 4.75），下一轮待讨论
关联：[第一轮卡片 / 联网优化](2026-12-17-card-warmth-and-web-link-separation-design.md) · [PRD](../../PRD.md) · [eval 说明](../../../eval/README.md)

## 1. 第二轮反馈

- `card-review-v2.md`（`v3-card` 的 6 张复测卡，作者已评）：relevance 5.00、specificity 5.00、warmth 3.67、click_intent 1.50（第一轮旧 7 张：relevance 5.00、specificity 4.14、warmth 2.71、click_intent 1.14）。
- 总备注原意：v3 的追问全是「日期 / 原话 / 细节」类事实查问，作者已经知道，卡片里也写了；应改成能引出**情绪价值 / 温柔评价**的邀请，如「你觉得我这件事情做得怎么样」「最近我心情不好，可以安慰安慰我吗」。
- 联网三条（`test-review-web-v2.md` 总备注「格式可以了」）已认可，要求继续扩充测试覆盖。

## 2. 本轮改动

### 2.1 卡片 `v4-card`

- 观察的收束从「回应的原则」改为「用一句直接对『你』说的真心话收住」，不是分析结论或格言。
- suggestions 改成 2–3 个**情感邀请**：点开是让 AI 结合日记给温柔评价、看见努力、安慰或轻鼓励，不是让作者复述事实；例如「你觉得我这件事情做得怎么样？」「这次我其实挺不容易的，你能看见我哪些努力？」「最近有点累，可以安慰安慰我吗？」。
- 仍然必须依据当前日记、贴着这张卡的具体事；不要泛泛「抱抱我」，不要问日期 / 人物 / 原话 / 数据，不问未来计划 / 假设 / 未记录想法；2–3 个不要只换说法重复。
- `RecentCard.prompt_version` 从 `v3-card` 升为 `v4-card`；`DeepSeekEngine.card` 的末尾约束同步改为「情感邀请，不是事实查问」。
- 不改 schema / API / DB / 前端。仍不新增第二个模型校验；先用真实样卡人工复评。

### 2.2 联网扩样（3 → 7 条）

在 `data/local/eval/local_web_cases.json` 保留已认可的 3 条，新增 4 条（gitignored，全部真实日记条目）：

1. `real-web-implicit-01`：没有明说「查一下」，只问「现在这个岗位一般要求哪些能力？」——检查会不会主动联网。
2. `real-web-privacy-01`：问题带个人日期 / 症状 / 细节（11 月 4 日讲海报、手抖、激光笔）——实际 query 不能带这些；只写公开主题词。
3. `real-web-nofill-01`：11 月 28 日没有日记，允许联网但问「上网帮我查查」——应直接说日记没记录，不拿网页补个人经历。
4. `real-web-multiturn-01`：第一轮「11 月 25 日我最后决定往哪个方向走？」，第二轮「能查一下那段时间这个方向常见的岗位要求吗？」——用「那段时间」继承时间范围、用会话记忆理解方向。

### 2.3 联网隐私与 fallback 小修

- 扩样发现 `real-web-privacy-01` 的 query 曾包含「手抖 / 激光笔晃动」等个人细节（未命中 8 字 n-gram，但属于可识别细节）。`WEB_ALLOWED_PROMPT` 收紧：query 只能写公开主题词，不能带个人经历、症状、情绪、物件、场景、数量、引语；宁可搜得泛一点或搜不到。
- `WEB_ALLOWED_PROMPT` 增加：网页不能补个人日记空白，日记里没有的个人经历直接说没记录，不要用 web_search 去查它。现有 3 条仍通过。
- `_scope_text`：range label 为「全部日记」时不再拼成「全部日记的日记里」，改为「全部的日记里」；补单测。这是 nofill 边界重跑时发现的文案 bug。

## 3. 验证

- 后端 184 tests；eval 24 tests；mock eval 40+6；ruff 通过。
- 7 条真实联网 live（DeepSeek + 智谱）：0 error；L1 全部通过（含 `web_leak_violations=0`、`web_source_valid=1.0`）；全部回答正文无 URL；边界 / no-fill 不联网。
  - `web-review-v3-report.md/json` 是 7 条总跑；`real-web-nofill-01` 在 fallback 文案修复后单条重跑（`web-nofill-rerun-*`），评表采用重跑结果。
  - 扩样过程中曾出现两种非确定性：隐私 query 曾带入症状细节（收紧 prompt 后通过）；隐私与多轮各出现过一次 `Web search` 后的 fallback / 时间继承失败（修正多轮措辞为「那段时间」、收紧 prompt 后通过）。**不能按一次通过声称稳定**；仍作本地人评抽检。
- v4 卡片：用真实 DB 副本 + 真实日记（只推后某条更新时间，不改正文 / 真实库）生成 6 张（12-12、12-08、12-06、11-27、11-25、11-16），`prompt_version=v4-card`，证据逐条可在日记找到。`data/local/eval/card-review-v3.md` 作者已评：relevance / specificity 5.00、warmth 4.50、click_intent 4.50，6 张均 ≥4；总备注基本认可，未发现仍在事实查问或被冒犯。
- 旧 `card-review.md`、`card-review-v2.md`、`test-review-web.md`、`test-review-web-v2.md` 保留；不覆盖评分。新增 4 条联网评表：`test-review-web-expansion.md`；作者评 warmth 4.75、specificity / honesty / willingness 5.00，无总备注。
- 不跑合成 Test 30+6，不改 judge / rubric；不提交 `data/local/`。

## 4. 未做 / 下一步

- 本轮卡片 v4 6 张已评且均 ≥4；是否增加卡片边界人评（补旧日期 / 删除 / 多更 / 稀疏 / fallback）仍需讨论，本轮未扩卡片用例数量。
- 联网新增 4 条已由作者复评；未把旧 3 条的评分直接套到新 4 条。
- 不声称联网搜索体验或卡片质量“通过”；只用自动检查 + 作者评分。
