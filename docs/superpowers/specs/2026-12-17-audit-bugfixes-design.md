# 2026-12-17 两侧审查修复（bug audit）

## 来源

两个只读审查 agent 分别检查 backend / frontend（main 8356ee4），用临时 DB / 合成日记 / 临时 Vitest 复现后给出发现。下面只记录确认要修的项；证据门禁、回答质量与旧 v1 清理不在本轮改。

## Backend

1. **删除全部后重启会再次 seed**：`_startup` 每次都用 `seed_if_empty`，只按日记数判断。修：`AppMeta` 写 `v2.auto_seed_done`（`seed_once`）；每次启动只在没有 marker 时尝试首次导入，非空 DB 首次启动也补 marker。`DELETE /api/data` 不删 `AppMeta`，所以删空后重启保持为空。手工 `make seed` 不受影响。
2. **空日记仍返回旧卡 / 永远 generating**：`current_card()` 在无 diary entry 时返回 `None`；`GET /api/recent-card` 直接返回 `card: null, status: ready`，不排后台任务；清空日记生成时删掉旧 `RecentCard`。会话详情用同一 `current_card()`，不再显示基于已删内容的旧卡。
3. **生成中进程中断留下 `generating_revision`**：启动时调用 `reset_generating_revision(session)` 清锁；若有当前 revision 的卡缺失，下一次读取可重新生成。唯一锁仍按原有行为防同一进程重复生成。
4. **时间解析丢年份**：解析前把「去年/今年 + 月（可带日/中文月份）」展开为明确年份；新增带年份的「YYYY年M月D日到D日」匹配（如 `2025年10月16日到19日`），不再被同月简写覆盖。`去年12月` 现在是 2025-12（覆盖不到则无范围），`今年9月` 只有 2026-09；`去年12月到今年2月` 跨年正确。
5. **超过 40 篇时编辑旧日期不算变更**：最近 40 篇只做 prompt 上下文，不再作为变更集；`changed` 从全部 entries 中按 `updated_at > previous.created_at` 找，并把 changed 加入 evidence 校验的 entry 集合，旧日期被编辑也能生成围绕该日的卡。

## Frontend

1. **保存请求在途继续输入会被清空**：保存中让写作 textarea `readOnly`、日期控件 disabled（Journal / Write / Edit 共用规则），不能产生晚到输入被成功回调清掉。请求结束后恢复。
2. **删除全部不清浏览器草稿**：设置页删除成功后调用 `clearDraft()`，并移除所有 `logsight.entry-draft.v1.*`；删除单篇也移除它自己的编辑草稿缓存，避免 dirty 草稿刷新后回写。
3. **最近卡轮询没有上限 / 错误伪装成空态**：`useRecentCard` 的 1.5s 轮询最多 10s，focus 可重新开始一个窗口；GET 失败设 `failed` 并暴露 error。RecallListPage 在无卡且出错时显示错误，不再显示「先写一篇日记」。
4. **离开聊天页不取消 SSE**：`streamChat` 接受 `AbortSignal`，`ChatPage` 卸载 / 换会话时 abort；abort 不显示错误，也不再 `load()`。重新进入后不会遇到后台会话仍占用 409。
5. **超长消息 / 失败丢输入**：Composer 用 `/api/meta.limits.max_message_chars` 做 `maxLength`；`responseError` 不再 stringify 整个 422 detail（含 input）；`send()` 返回是否被 HTTP 接受，Composer 在提交前清空、被拒时把文字放回（accepted 后即使 SSE error 也不还原，避免重复消息）。
   具体：`streamChat(..., options)` 增加 `{sourceCardId?, signal?, onAccepted?}`，`onAccepted` 在 `response.ok` 后触发。

## 验证

- 新增单测覆盖每项后端修复（seed 后重启 / 空日记 / 启动清锁 / 旧日期第 41 篇 / 时间年份）和前端修复（保存中不可编辑 / 删除本地草稿 / 轮询上限 / abort / 超长与失败还原）。
- 回归：`make test`、`make lint`、`make web-test`、`make web-typecheck`、`make e2e`（隔离 DB）、`make eval-chat`、`pytest eval/test_chat_metrics.py`、main CI。
- 不重跑旧合成 Test，不声称正式 Test 验收通过。
