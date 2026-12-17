# 最近卡兜底与范围一致（2026-12-17）

## 问题

真实语料边界复测（`data/local/eval/card-boundary-recheck-raw.json`，gitignored）发现：补写旧日期 2026-11-16 时，如果卡片模型输出没通过校验，`CardGenerator` 的兜底卡取的是**最新日记** 2026-12-12，但 `range_json` 来自本次 `changed`，仍是 2026-11-16。结果：
- 卡片观察和 evidence 是 12-12，标明范围却是 11-16；
- 点 suggestion 后时间锚点会是 11-16，日记里却没有卡片所说的内容；
- 该情况属于证据 / 范围不一致，不是模型质量波动。

## 决定

- 兜底卡改用 `changed[-1]`，即本次变更里日期最晚的一篇，而不是全局最新的 `entries_asc[-1]`。`range` 本来就从 `changed[0]` 到 `changed[-1]`，所以兜底 evidence 落在卡范围内，也与这次更新相关。
- 不改正常模型路径、v4 卡片 prompt、range 生成方式、兜底文案或建议；只修兜底选中哪一篇日记。
- 修复后在同一个真实库副本上重新生成四个边界卡（删除 / 多条更新 / 稀疏 / 模型失败兜底），保留修复前的 raw 文件作对比。

## 验证

- 单测：旧日期补写 + 强制坏模型输出时，兜底卡 evidence 与观察使用该旧日期日记；原「最新一篇」的默认无历史场景仍取最新。
- 复跑 `data/local/eval/gen_card_boundary_recheck.py`：四个场景的 `evidence_in_card_range` 为真，删除场景不引用已删除内容，`evidence_valid` 为真。
- 不修改真实库；不把这个边界抽检当正式 Test 验收。

## 复测结果（2026-12-17）

- 删除 12-12 后：卡范围 12-03–12-08，3 条证据在范围内，未出现已删内容。
- 同时更新 12-08 + 12-12：卡范围 12-08–12-12，两条日期都在 evidence 里；观察只选了 12-12。
- 稀疏（只有 6-01 一篇）：范围 6-01–6-01，3 条证据在内。
- 补写 11-16 强制模型失败：兜底范围 11-16–11-16，observation/evidence 都是 11-16。兜底文案仍是旧模板（未改）。
- 作者复评（本地 `data/local/eval/card-boundary-review.md`）：relevance 5.00、specificity 4.75、warmth 5.00、click_intent 4.75，4/4 边界成立。
