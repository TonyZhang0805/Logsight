## What

<!-- 一段话：改了什么。 -->

## Why

<!-- 对应开发计划 Task；或 PRD 章节、bug、设计文档链接。 -->

- Plan task:
- Spec / issue:

## How verified

- [ ] `make lint`
- [ ] `make test`
- [ ] `make web-typecheck`
- [ ] `make web-test`
- [ ] `make web-build`
- [ ] `make e2e`（UI/路由/关键流程）
- [ ] `make eval-chat`（20 dev + 20 validation + 3/3 卡；改 chat prompt / context / evidence / card / web / pipeline 时）
- [ ] `make eval-chat-test`（30 + 6 卡；仅冻结后/发布前跑一次）
- [ ] 隐私检查：`git diff --name-only | grep -E '^data/local/'` 无结果

结果/命令输出（简短）：

```text

```

## Eval impact

<!-- 改 chat prompt / context / evidence / card / web / judge 时必填；否则写“不适用”。 -->

| Metric | Before | After |
|---|---|---|
| evidence_validity |  |  |
| critical_must_cite |  |  |
| must_not_claim_violations |  |  |
| refusal_accuracy |  |  |
| range_violations |  |  |
| web_query_leak |  |  |
| author_warmth |  |  |
| author_specificity |  |  |
| card_evidence_validity |  |  |
| cost_per_answer |  |  |
| p95_latency |  |  |

- eval_set_version：
- prompt_version：
- context_version：
- pipeline_version：
- model_config：
- Test / 新 holdout 是否被用于调参：否
- 失败样例/报告路径：

## Risk / rollback

<!-- 最坏情况、影响面、回滚方式（revert / alembic downgrade / 备份）。 -->

## Checklist

- [ ] 一个 PR 只对应一个开发计划 Task
- [ ] 测试已加/更新；CI 绿
- [ ] 评测门禁已过（如适用），没有在 Test / 新 holdout 上调参
- [ ] 没有提交 `data/local/`、`.env*`、密钥、真实人名/日记
- [ ] 截图/录屏使用匿名数据
- [ ] 行为/指标/命令变化已同步 PRD、设计文档、AGENTS.md
- [ ] 迁移可升级、可回滚（如适用）
- [ ] PR 不超过 ~400 行 / ~10 个文件；超出已说明原因
