# 证据门禁 repair 收口（2026-12-17）

## 背景

卡片点击闭环修后 3 轮 18 次复跑里，17/18 有证据、1/18 落到 refusal 兜底。

- 失败样例：第一次校验 `entry_not_found`（模型给错 entry_id），repair 后仍 `unsupported_date`（正文写了「十二月三日」，但没有对应 evidence），最后兜底。
- 原流程只有一次 repair，且 repair prompt 只说「正文提到了具体日期，没有对应证据」，没有指出是哪一天；模型有几次本可修正的错误，因此多给了模型一次机会。

## 决定

- 证据门禁的判定规则保持不变：entry 存在 / seen / 在范围内、quote 逐字且够长、日期有 evidence 支撑、evidence 不超 6 条、used_ranges 不越界。
- 校验失败后最多允许 **2 次 repair**（合计最多 3 次回答尝试）；全部失败仍走原温柔 refusal 兜底。总超时 75s 保持不变。
- `EvidenceError` 增加可选 `detail`。可定位的失败把具体对象带回 repair prompt：`unsupported_date` 带出未受支持的日期（例如 `7月3日`），`entry_not_found` / `entry_not_seen` / `entry_out_of_range` 带出对应 entry_id，`too_many_evidence` 带出条数。日志仍只记录 reason 和 phase，不记录回答、日记或 detail。
- repair prompt 在通用校验要求后追加针对性提示：日期要补对应逐字 evidence 或从正文删掉；entry_id 使用上下文里的有效 id。
- 每次校验失败仍先 `retract` 草稿、把上一版 JSON 和带 detail 的 repair prompt 回给模型、再流式重说；repair 轮返回 tool action / 超时行为不变。
- 为保持单一职责，`ReviewEngine` 协议另在 v1 清理中改名为 `ChatEngine`；不影响接口。

## 验证

- 单测：unsupported date 的 detail 与 repair prompt 带日期；错误 entry_id 带 id；第一次 repair 仍可恢复；**第二次 repair** 也能恢复；永远坏证据会在 3 次尝试后 fallback；原首轮成功 / tool / 超时 / 空答案路径不变。
- 用修后同一组 6 条 clickthrough 再跑 3 个完整轮次，记录 repair 次数和最终 refusal 数。若仍有兜底，如实报告，不把这一次样本称为彻底消失。
- 不更新旧合成 Test；不把这次可靠性测量当正式 Test。真实语料输出只放 `data/local/eval/`。


## 验证记录（2026-12-17）

- `pytest` 193 passed；ruff 通过；新增 detail / 两次 repair 恢复 / 三次仍失败 fallback 单测。
- 真实 clickthrough 同一组 6 条再跑 3 轮 18 次：全部有证据（17 recall + 1 support 带证据），0 兜底、0 error、0 联网。本轮没有触发过 repair，只说明该样本未复现旧失败；两次 repair 的修复路径由单测证明。
- 旧结果保留在本地：`data/local/eval/card-clickthrough-gatefix1/2/3-raw.json`；此前 1/18 的失败尝试为 `card-clickthrough-post2-raw.json`。
