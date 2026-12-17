# v1 死代码清理（2026-12-17）

## 背景

v2 已取代 v1 的五维回顾 / 报告 / diff / ask，但仓库里还留着已经没有任何活跃调用方的 v1 代码：
- `backend/app/evidence.py`、`versioning.py`；
- `app/engine.py` 的 `extract / insights / summary / diff / ask_step / answer` 及只服务它们的 helper / schema / 配置；
- 旧 v1 eval harness、旧 `make eval-dev / eval-final` 入口。

这些死代码会让“哪些是当前行为”变得不清楚，也增加搜索与维护成本。

## 清理范围

删除：
- `backend/app/evidence.py`、`backend/app/versioning.py`；
- `engine.py` 的旧 v1 方法、旧 schema import、旧 helper、`DIMENSION_DEFS` / `QUOTA` / `PROMPT_VERSION`；
- `schemas.py` 中只服务 v1 的 enums / review / insight / ask / agent schemas（保留 entry / draft API 的 7 个模型）；
- `eval/run.py`、`live.py`、`metrics.py`、`judge.py`、`eval_cases.py`、`test_eval_metrics.py`、`cases.json`、`cases_acceptance.json`；
- `Makefile` 的 `eval-dev` / `eval-final`，以及 README / eval README / AGENTS / PR 指南里的对应入口；
- `Settings` / `.env.example` 中旧 engine 专用的 `extract_model` / `insight_model`（本机 `.env.local` 不动）。

重命名：
- `ReviewEngine` 协议 → `ChatEngine`（现在只描述时间解析和对话能力）。

保留：
- `/api/data` 仍用 `models.py` 的 v1 表模型清空旧数据库；旧表与 Alembic 历史迁移不删。
- `data/sample/` 匿名样例和 2026-12-05 历史结果文件保留作记录。
- v1 历史 plan / 架构文档保留（它们不是当前运行路径）。

## 验证

- `make lint`、`make test` 193 passed、`pytest eval/test_chat_metrics.py` 24 passed、mock eval 40 + 6 卡通过。
- `git grep` 检查被删模块 / 入口在现行文档和代码里无引用；历史 plan / 旧结果引用除外。
- 不修改数据库 schema、不碰真实日记库。
