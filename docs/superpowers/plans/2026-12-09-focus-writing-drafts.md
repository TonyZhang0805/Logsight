# 专注写作页与草稿持久化实施计划

> 日期：2026-12-09
> 状态：已实现
> 设计：[2026-12-09-focus-writing-drafts-design.md](../specs/2026-12-09-focus-writing-drafts-design.md)

## 任务

- [x] 后端：`drafts` 单例表 + `Draft` model + Alembic migration。
- [x] 后端：`GET / PUT / DELETE /api/draft`，空白内容清除，SQLite upsert。
- [x] 后端：创建日记时同事务清除草稿；GET 清理保存后迟到的 autosave。
- [x] 后端：`DELETE /api/data` 一并清除草稿。
- [x] 后端测试：初始为空、往返、改日期、空白清除、删除、重启恢复、保存后清除、迟到写入清理、超长校验。
- [x] 前端：`DraftProvider` + localStorage 镜像 + 600ms debounce + 恢复优先级 + 跨标签页监听。
- [x] 前端：`/write` 专注写作页，focused shell，日期 / 字数 / 草稿状态 / ⌘Enter 保存。
- [x] 前端：列表 composer 接入同一草稿，增加「专注写作」入口与保存状态。
- [x] 前端：保存成功后清空草稿并回列表；保存失败保留草稿。
- [x] 前端测试：跨页一致、服务端恢复、remount 恢复、干净缓存被服务端清除、保存后清空。
- [x] E2E：`/write` → 列表 → 回忆 → 列表 → reload → `/write` → 保存 → reload 清空。
- [x] 样式：专注页纸张布局、草稿状态、移动端折叠。
- [x] 文档：PRD / README / AGENTS / 设计文档同步。

## 验证命令

```bash
make test        # 165 passed
make web-test    # 13 passed
make e2e         # 4 passed
make web-build
```

## 备注

- E2E 使用 `/#/write`（应用是 HashRouter）。
- 真实 API 仍在 8010；E2E 需要先停止真实 API，让 Playwright 用临时 DB 启动。

## 2026-12-15 增补：编辑草稿与日期冲突

- [x] 后端：`entry_drafts` 表（按 entry_id，外键级联）+ Alembic migration。
- [x] 后端：`GET/PUT/DELETE /api/entries/{id}/draft`；空串保留、等于原文则清除、`base_content_hash` 防迟到 autosave。
- [x] 后端：`PATCH` 成功同事务清编辑草稿；删除日记级联清草稿；`DELETE /api/data` 清编辑草稿。
- [x] 后端测试：往返、空白草稿、等于原文清除、PATCH 清除、删除级联、base hash 409、重启恢复、缺失 404、超长 422。
- [x] 前端：`/write/:entryId` 复用 `WritingDesk`；列表「编辑」和日记原文页「编辑这篇日记」进入专注页，移除 `window.prompt`。
- [x] 前端：`useEntryDraft` 自动保存编辑草稿（localStorage + 服务端）；原文页仍显示原文，并提示「继续编辑」。
- [x] 前端：`useDateGuard` + `DateConflictDialog`；选择已有日记的日期提示，可退出或进入当天编辑；保存 409 也走同一对话框。
- [x] 前端测试：编辑页加载、跨页/重开恢复、保存清除、空串草稿、列表日期冲突、写日记日期冲突。
- [x] E2E：列表编辑进入专注页、未保存时查看原文、继续编辑恢复、保存生效；选择已有日期弹窗并可进入编辑。
- [x] 文档：PRD / README / AGENTS / 设计文档同步。

验证：`make test` 176 passed；`make web-test` 19 passed；`make e2e` 6 passed；`make web-build` 通过。
