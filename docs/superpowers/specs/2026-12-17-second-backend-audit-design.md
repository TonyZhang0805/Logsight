# 2026-12-17 第二轮后端审查修复

## 来源

两个只读审查 agent（backend / frontend）在 `main` `bbc6205` 上用临时 SQLite、临时 Vitest 副本复现。这里只记录确认要修的后端项；前端项在前端审查修复记录里。没有触碰真实日记数据，也不改变回答 / 卡片 prompt。

## 后端修复

1. **清空全部数据时在途最近卡复活**：`DELETE /api/data` 不再删 `DiaryMeta`，改为保留单例并把 `revision` 单调推进、清 `generating_revision`；`CardGenerator` 在模型 await 后原子复核 revision 与锁再写卡。清空后的新日记不会与旧卡撞同一 revision，也不暴露已删日记的旧卡证据。
2. **时间区间年份丢失**：`combined` 让右端点继承左端年份（左端有明确年时；跨年时右端 +1 年；两端无年且顺序倒置时把左端放回上一年，避免 `TimeRange` 自动 swap 成一整年）。`去年/今年` 在枚举连接词（和 / 与 / 及 / 、）间共享；`YYYY年M月和N月` 也共享年；`YYYY年<中文月日>` 归一化；如 `2025年10月16日到11月2日`、`去年1月到3月`、`去年1月和3月`、`12月5号到1月2号`、`2025年十月十六日` 均按预期解析，超出覆盖范围不再被错误扩成覆盖内范围。
3. **revision 丢失自增 / 新库建档竞态**：`get_or_create_meta` 用 SQLite `INSERT ... ON CONFLICT DO NOTHING`；`bump_revision` 用原子 upsert `revision = revision + 1`，不再读内存旧值回写。
4. **同日并发创建 500**：`create_entry` 保留先查后插的 409 快路径，并在 `commit` 捕获 `IntegrityError`，确认是同日冲突后 rollback 并返回 409；新库首写可并发建 `DiaryMeta`；并发不同日期各 +1 revision。
5. **最近卡 evidence 超出卡片 range**：模型引用近期上下文但不在本次 `changed` 日期范围（`range_json`）内时不再接受；校验集合按 `range_start..range_end` 过滤，过滤后无有效证据则走原兜底（`changed[-1]`）。
6. **保存日记后迟到 autosave 复活草稿**：`PUT /api/draft` 对已有日记的日期返回 409（不再写草稿）；`GET /api/draft` 只要草稿日期已有 entry 就删除并返回 `null`，不再只比较正文是否相等。前端清草稿 / 迟到请求失效见前端审查文档。
7. **证据门禁误杀：“12月5日”问题 + “2026年12月5日”回答**：问题中无年份日期以 `(None, month, day)` 进入 supported；答案可补年份（同一月日），但问题本身写了年份而答案年不同仍拒。
8. **`make seed` / `load_corpus` 改日记不 bump revision**：`load_corpus` 只在有新增 / 更新时调用 `bump_revision`，随后当前卡会按旧 revision 判定为过期；重复执行且无变化不 bump。
9. **`GET /api/entries?q=&from=&to=` 漏结果**：日期条件（FTS 表里的 `entry_date`）进入 FTS 查询、在 `LIMIT` 之前，不再先截 100 条再按日期过滤；FTS 失败仍走带日期条件的 LIKE 回退。
10. **会话列表时间早 8 小时**：`ConversationRead` / `MessageRead` / `RecentCardRead` 的时间字段加 UTC 序列化（naive SQLite 值补 `+00:00`）；嵌套 `ChatEvidence.entry_updated_at` 同样处理。

## 复核

修复后让原 backend 审计 agent 只读看 diff，确认原 9 项已修，同时发现并修了两个本轮引入的问题：

- 旧 revision 的 `generate()` 不能抢当前 revision 的锁：入口要求 `target == current`，拿锁 UPDATE 的条件也要求 `revision == target`；旧 target 直接返回 latest，不再调模型或覆盖当前锁。
- 证据门禁“问题无年、答案补年”不能变成任意年份放行：无年问题只接受与同月日 evidence 相符的年份；没有这样的 evidence 时只接受由 `now`（Asia/Hong_Kong 日期）推断的单一 preferred year。显式年份识别也从仅 `20xx` 扩到任意 4 位，避免 1999 等写成年份再被当成无年。

## 验证

- 新增 / 修改后端单测覆盖上述 10 项（含并发：同日 POST 一次 201 一次 409、空库并发首写、陈旧 session 的 revision +1、清空期间慢模型卡生成）；`backend`: **226 passed**，`ruff` 通过。
- `make eval-chat`：40 cases / 6 cards，0 errors；`eval/test_chat_metrics.py` 24 passed。mock 只验证 harness 和证据 / range 不回归，不是质量或正式 Test 通过。
- 该轮没有改 prompt / 评分标准，未重跑旧 Test，也不声称正式验收。
