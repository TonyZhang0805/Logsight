# 卡片建议追问的时间锚点与空范围 clarify（2026-12-17）

## 背景

v4 最近卡的 6 条建议追问点开抽检发现：回答质量在拿到日记时不错，但点击闭环有两个断点。

- 点 suggestion 只发送文字；时间解析在拼入 `【当前回忆卡】` 之前运行，拿不到卡片日期。2026-12-12 那张卡的「我熬到凌晨背公式…」在 4 轮里只有 2 轮拿到日记，另 2 轮 `ranges=[]`，回答只能变成无证据的 `support`。
- 时间解析器在没有任何可用范围时会返回 `clarify`（例如「你没有提到具体考试日期…」），但流水线没有显示或处理它，而是带着空范围继续调用回答模型，最后说「没找到足够的细节」。

细节记录在本地 `data/local/eval/card-clickthrough-review.md`（gitignored，含真实内容，不提交）。

## 决定

### 1. 点击来源只通过请求字段携带，且服务端要校验

`POST /api/conversations/{id}/messages` 的可选字段：

```json
{"content": "...", "allow_web": true, "source_card_id": "<recent card id>"}
```

- 只有卡片 suggestion 被点击时，前端才带 `source_card_id`；手动输入不改变协议行为。
- 服务端只在这张卡是当前最近卡、且 `content` 去掉首尾空白后与卡片 `suggestions_json` 中的一条逐字相同时，才把它当作来源。否则静默忽略并走原路，不返回 4xx。
- 不加数据库列、不做迁移；它只影响这一轮的时间解析，不是证据，也不改写消息正文。

### 2. 卡片范围只作为时间解析器的兜底锚点

- `ChatPipeline.run` 在 `resolve_time` 前取当前卡；来源校验通过时，把 `card.range_json` 转为 `TimeRange` 传入 `resolve_time` / `DeepSeekEngine.resolve_time` 的时间解析 prompt。
- prompt 说明：卡片范围是用户刚点建议追问的指代锚点；问题没有明确日期时，「那天 / 这次」优先按该卡范围理解；若题面明确说「这几周 / 这学期 / 最近」等，则仍按题面取更宽范围；这个提示不是日记证据。
- 仅影响原本会走模型兜底的 `anchor` / `ambiguous` 路径。显式日期规则、`shift_previous`、fact/mood 默认范围、`question_type` 的优先级均不变。`card_range` 不自动写进最终 `used_ranges`。

### 3. 只有「无范围 + clarify」提前返回一条澄清回答

- `resolve_time` 返回 `ranges == []` 且 `clarify` 非空时，不再构建空上下文，也不调用主回答模型。
- 保存一条 `answer_type="clarify"`、`status="clarify"` 的助手消息：正文是 `clarify`，`evidence=[]`、`used_ranges=[]`、`web_searches=[]`、`tool_calls=0`，照常记录解析用到的 usage / cost 和当前 `card_id`。
- 事件顺序仍是 `status → ranges → evidence → web_sources → done`；不发 `retract`，不伪造日记内容。
- 如果解析器同时给了可用范围，即使 `clarify` 字段非空，仍按原逻辑使用范围并继续回答（不改变已成功的 mood 默认范围行为）。

### 4. 证据门禁只增加诊断，不改规则

- 证据校验失败时记录 phase（首次 / repair）与 `EvidenceError.reason`，不记录问题、回答正文或 quote。
- 本次不放宽 quote、范围或条数校验。若复跑仍有最终 refusal，按原因单列并继续定位；随后 `2026-12-17-evidence-gate-repair-design.md` 把 repair 上限从 1 次提高到 2 次，并给日期 / entry 错误带具体 detail。

## 验收

- 后端/前端单测覆盖：合法来源 hint、无效来源、逐字匹配校验、解析 prompt 的 hint、范围仍在时不清空为 clarify、空范围 clarify 直接落库且不调用回答模型。
- 固定 6 条 v4 建议追问经真实点击路径跑 3 个完整轮次；不再出现「时间解析拿不到日期 → 空范围 → 无证据 support」。若仍有证据门禁回退，单独记录原因，不把它当通过。
- 不修改 v4 卡片 prompt、回答 prompt、证据门禁阈值和联网规则；不把这个抽检当正式 Test 验收。

## 验证记录（2026-12-17）

- 后端 190 测试、前端 Vitest 26、E2E 6、评测单测 24、mock eval 40 + 6 卡通过。
- 修后同一组 6 条追问跑 3 轮（18 次）：18/18 都收到卡片范围提示，解析结果非空，`used_ranges` 含卡片日期；17/18 有证据（16 recall + 1 support 带证据），1 次证据门禁 refusal（第 2 轮 12-06：`entry_not_found` → repair 后 `unsupported_date`），0 error、0 联网。
- 证据门禁的偶发兜底不是这次修的时间锚点问题，保留观察。质量复评表在本地 `data/local/eval/card-clickthrough-review-v2.md`：作者已评 warmth 4.83、specificity 5.00、honesty 5.00、willingness 5.00，6/6 都「接住」，四维均 ≥4。
