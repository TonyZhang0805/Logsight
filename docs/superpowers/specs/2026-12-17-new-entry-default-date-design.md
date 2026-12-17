# 新日记默认日期：最近的空日期（2026-12-17）

## 背景

列表内联 composer 与 `/write` 共享的草稿在保存后由 `clearDraft()` 重置为 `todayLocal()`。如果今天已经保存了日记，页面仍默认今天、输入框也还能写；再保存才弹日期冲突。用户每次都要手动往前挑一天。

## 行为

- 没有草稿内容时，新日记的默认日期由服务端计算：
  - 今天（Asia/Hong_Kong）没有日记 → 今天；
  - 今天已有日记 → 从今天开始向前找，取**距离今天最近**的没有日记的日期。
- 规则只在没有新日记草稿时应用：无草稿首次加载，以及 `clearDraft()`（保存成功 / 删除全部后）之后。已有 local / 服务端草稿、用户手动选的日期、正在输入的内容都不被覆盖。
- `clearDraft()` 先把日期重置为今天，再异步取默认日期；取回前用户一旦输入或改日期，以用户操作为准（请求序号 + dirty 检查防止迟到结果覆盖）。
- 查询失败 / 返回非法日期时保留今天，不阻塞写日记。
- 相关请求 `Cache-Control: no-store`，避免保存后拿到旧日期。

## API

`GET /api/entries/available-date` → `{"date": "YYYY-MM-DD"}`（定义在 `/{entry_id}` 路由之前）。

- 计算函数：`app.services.diary.nearest_available_date(db, today=None)`；只考虑 ≤ 今天的 entry。
- 不要求修改已有 entry / 日期冲突对话框的行为：手动选已有日期仍弹冲突对话框；编辑页日期仍固定。
- `/write` 与列表页共用 `DraftContext`，因此两个入口都会自动使用该默认日期。

## 验证

- 后端：无日记 → 今天；今天+昨天(+前天空)有空档 → 最近空档；连续占用会继续向前；路由可达且 `no-store`。
- 前端：无草稿首次加载取默认日期；dirty 草稿不被覆盖；`clearDraft()` 后会重新取默认日期。
- 回归：已有 Write / Edit / Journal / DraftContext 测试、`make test`、`npm run test`、typecheck、build、隔离 E2E。
