# 日记日期不能选未来（2026-12-17）

## 规则

- 日记日期只能是今天或过去；未来日期不可选、也不能保存。
- 前端两个新日记入口（列表内联 composer / `/write`）的 date input 加 `max=todayLocal()`；`useDateGuard.requestDateChange` 对未来日期不更新日期，并显示「不能选择未来的日期，只能写今天或更早的日记。」。
- 服务端防御：`POST /api/entries` 与 `PUT /api/draft` 的 `entry_date > today_hk()` 返回 422，detail 为「不能写未来的日记，只能写今天或过去的日期」；`today_hk()` 使用 Asia/Hong_Kong。
- 编辑已有日记日期仍固定；手选已有日期仍走日期冲突对话框。该限制不追溯删除 / 修改历史上已经不存在的未来记录。

## 验证

- 后端：2030 年日期不得创建、不得保存为草稿；合法过去日期仍可创建。
- 前端：两个入口的 date input 有 `max`；输入未来日期后显示提示、日期值保持原值。
- 回归 `make test`、`npm run test`、lint、typecheck、build、隔离 E2E。
