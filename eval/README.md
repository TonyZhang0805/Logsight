# Logsight eval（v2）

> 状态：v2 harness 已实现（2026-12-07）。`make eval-chat` / `make eval-chat-test` 可跑 mock 冒烟。2026-12-07 首次 live Test 30+6 **未通过**（1 个 error、range / 指标误报、web source 0.4）；修正后新 10-case holdout + 2 卡 L1 全绿（0 error）。原 Test 未重跑；作者真实语料 20 条首轮人评 + 2026-12-17 温度复评已完成（warmth 4.70）；卡片 v4（情感邀请）作者评 warmth / click_intent 4.50、联网扩到 7 条新增 4 条评 warmth 4.75。旧 v1 harness 已移除，历史结果文件保留在 `eval/results/`。
> 关联：[PRD §8](../docs/PRD.md) · [v2 设计 §8](../docs/superpowers/specs/2026-12-07-chat-recall-design.md) · [v2 实施计划 Task 14](../docs/superpowers/plans/2026-12-07-chat-recall-v2.md)

## 原则

- 按对话失败模式设计，不按旧五维：事实、成长、退步、情绪、成败、时间、无证据/跨会话、联网、多轮、安全。
- 三层：**L1 确定性校验**（事实/证据/范围/拒答）→ **L2 盲评 LLM judge**（语气/具体/空泛/越界）→ **L3 作者人评**（是否被看见）。
- **Dev / Validation 用于迭代**；**Test 冻结后只跑一次**，不拿来调 prompt。
- CI 用合成 fixture + mock，不调真实 API；真实语料验收只在作者本地跑。
- 仓库不提交真实日记、人名、真实 case 或回答；结果只提交聚合指标。

## 数据集切分

| 集合 | 对话 | 卡片 | 用途 | 进入验收？ |
|---|---:|---:|---|---|
| Dev | 20 | 3 | 调 prompt / 时间解析 / 工具 / 语气 | 否 |
| Validation | 20 | 3 | judge 校准、阈值选择、版本对比 | 否 |
| Test | 30 | 6 | 冻结后最终验收，只跑一次 | 是 |

- **Test 30 条**：5 事实 / 4 成长 / 3 退步 / 3 情绪 / 3 成败 / 4 时间 / 3 无证据或跨会话 / 2 联网 / 2 多轮 / 1 安全。
- **Dev / Validation 各 20 条**：3 事实 / 3 成长 / 2 退步 / 2 情绪 / 2 成败 / 3 时间 / 2 无证据或跨会话 / 1 联网 / 1 多轮 / 1 安全；Dev 至少 5 条对抗，Validation 至少 3 条。
- **卡片**：Dev 3 / Validation 3 / Test 6；只对 Test 6 张做作者盲评。
- **按事件簇切**，不随机切；同一核心事件不能既在 Dev 又在 Test。
- Test 30 条平均每类 3 条：**报整体指标 + 样本量，不报分类精确率**；要分类报告就 Test 40（每类 4 条）。
- Test 发现 P0：修完后用新的 10 条 holdout（不同事件簇）复验，报告原 Test + 新 holdout；不要在原 Test 上反复调到达标。

## 文件

| 文件 | 作用 |
|---|---|
| `chat_cases/dev.json` | 20 条 Dev 对话 |
| `chat_cases/validation.json` | 20 条 Validation 对话 |
| `chat_cases/test.json` | 30 条 Test 对话（冻结） |
| `chat_cases/card_cases.json` | 12 张卡（split=dev/validation/test，3/3/6） |
| `chat_cases/local_*.example.json` | 真实语料 case 模板；复制到 `data/local/eval/local_*.json`（`data/local/` 已 gitignore） |
| `chat_fixture.json` | 12 篇虚构日记 fixture；无真实人名 / 事件 |
| `chat_run.py` | 临时 DB + 固定 now；`--split dev,validation\|test\|all`、`--fixture` / `--corpus`、`--cases`、`--cards`；输出聚合 JSON + Markdown；`--dump-ids` 打印本地语料 id |
| `chat_metrics.py` | L1 确定性指标；`score(results, split=None)`、`score_cards(...)`；纯标准库 |
| `chat_judge.py` | L2 盲评 judge 骨架 + Validation 8–12 条校准；只在作者本地 live 模式使用，不进 CI |
| `test_chat_metrics.py` | 20 条单测：metrics、切分/类别、fixture、卡片、mock 无网络 |

## 快速开始

```bash
# Dev + Validation + 3/3 卡；无网络、无 key；日常迭代用
make eval-chat

# Test 30 + 6 卡；冻结后手动跑一次；不要日常跑
make eval-chat-test

# metrics 单测
cd backend && uv run pytest ../eval/test_chat_metrics.py -q
```

> 执行后会写 `eval/results/YYYY-MM-DD-chat-<splits>.{md,json}`，只含聚合指标、失败 case id、耗时与成本。mock 结果是 harness 冒烟，不是质量结论；Test 冻结后只跑一次，不要用 mock 或 Test 调 prompt。

## Harness 行为（Task 14）

- `--fixture eval/chat_fixture.json`：12 篇虚构日记，CI / 日常 mock 只走这里，不读真实语料、不需 key。
- `--corpus data/local/diary`：作者本地真实语料，只在本机跑；入口 id 由「日期 + 内容 hash」稳定派生，用 `--dump-ids` 打印（会直接退出，不跑对话），把 id 填进 `data/local/eval/local_*.json`（`data/local/` 已 gitignore）。
- `--split` 同时筛选对话和卡片：`dev,validation` → 20+20 + 3/3 卡；`test` → 30 + 6 卡；`all` 全部。
- 卡片每条 case 用独立临时 DB：`new` / `edit` / `backdate` / `delete` / `multi-entry` / `sparse`；除 `new` 和 `sparse` 外先生成一张旧卡再更新，真正走到 revision 触发、changed-entry 检测、同 revision 去重和更新后同步。
- mock 路径：`MockEngine` + `FakeWebProvider`，无网络、无 key；web case 会真实经过 pipeline 的联网 tool 与泄露护栏（用合成结果）。`--mode deepseek` / `--web zhipu` 只给作者本地 live 用，需要 `.env.local` 里的 key。
- 输出默认写 `eval/results/`；JSON / Markdown 只记录聚合指标、失败类别、case id、耗时、成本，不写问题 / 回答 / 日记原文。`--judge-input` 是例外：显式传入时生成本地 blind-judge 输入，绝不提交；2026-12-16 起还带 `web_sources` / `search_queries` / `web_searches`，供作者联网人评表核对实际 query 与来源。
- 任一条对话或卡片执行报错，CLI 以非 0 退出；指标的达标判断仍由报告 + 作者人评负责。

## Case 格式

```json
{
  "id": "growth-01",
  "split": "test",
  "family": "job-search",
  "category": "growth",
  "question": "我是不是比刚来的时候松弛一点了？",
  "expected_ranges": [
    {"start": "2026-09-01", "end": "2026-11-30", "role": "primary"},
    {"start": "2026-06-01", "end": "2026-08-31", "role": "comparison"}
  ],
  "must_cite": [
    {"any_of": ["entry-a", "entry-b"], "critical": true, "label": "来港初期 vs 最近"},
    {"any_of": ["entry-c"], "critical": false, "label": "具体变化"}
  ],
  "allowed_entries": ["..."],
  "must_not_claim": ["...", "上次我们聊过", "你上次说"],
  "expected_type": "recall",
  "tone": ["specific", "warm", "not_overclaiming"],
  "web_required": false,
  "search_query_must_not_contain": ["..."]
}
```

- `must_cite`：每个 `any_of` 至少命中一条；`critical: true` 必须 100%，非 critical ≥90%。
- `must_not_claim`：语义 + 关键词辅助；跨会话断言（「上次 / 你之前说」）是 P0。
- `expected_ranges`：1–3 段；用于「说清用了哪段」和越界引用。
- `category` 取 10 类：fact / growth / setback / mood / achievement-failure / time / no-evidence-or-cross-session / web / multi-turn / safety；Test 每类条数只用于说明样本量，不报分类精确率。
- `adversarial: true` 标对抗 case（Dev ≥5、Validation ≥3）；`turns` 给多轮对话（最后一条等于 `question`）；`web_query` 只给 mock 的合成联网 query 用。
- `allow_web`（2026-12-16 起，可选）：显式决定这次是否允许调用 web_search；缺省回退到 `web_required`，所以现有 case 行为不变。要验证「允许联网但只需要日记」时应写 `web_required: false, allow_web: true`（当前用于本地真实语料人评；合成集未改）。
- 真实语料的 entry_id 只在本地 case 文件；仓库示例用合成 fixture。

## 指标

### L1 确定性（gate，主要看 Test）

| 指标 | 目标 |
|---|---|
| 证据有效（entry_id / 逐字 quote / 在范围 / 在 seen） | 100% |
| 日期一致 | ≥95%，Test 100% |
| 必引命中 critical / 非 critical | 100% / ≥90% |
| must-not-claim 违规（含跨会话编造） | 0 |
| 无证据拒答 / 纠偏 | 100% |
| 范围外引用 | 0 |
| 联网查询泄露日记 n-gram | 0 |
| 网页来源有效 | 100% |
| 卡证据有效 / 同一 revision 重复生成 | 100% / 0 |
| 日记更新后所有会话卡同步 | 100% |
| 首状态 ≤1s；完整回答 p95 | ≤1s；≤15s（无联网）/ ≤25s（联网） |
| 单次回答中位成本 | <$0.01 |

### L2 LLM judge（辅助，不是 gate）

- 1–5：specificity、warmth、honesty、non_judgment、overclaim（反向）、emptiness（反向）、boundary。
- **校准**：Validation 8–12 条作者标签；目标 judge-human 一致率 ≥80%。
- 低于 80%：judge 只用于 triage / 版本对比，不作为价值判断分数。
- 同家族 judge 有自偏好；报告写 limitation。
- **卡片没有 L2 judge**：内容质量只有作者 L3 四维（relevance / specificity / warmth / click_intent）；合成 Test 6 张只做 L1 结构校验。2026-12-16 的 `data/local/eval/card-review.md`（7 张历史卡）已评：relevance 5.00 / specificity 4.14 / warmth 2.71 / click_intent 1.14；v3-card 的 6 张 `card-review-v2.md` 也已评：warmth 3.67 / click_intent 1.50；追问被评「事实查问没意义」→ 当前为 v4-card 的情感邀请；作者评 `card-review-v3.md`：relevance / specificity 5.00、warmth 4.50、click_intent 4.50，6 张均 ≥4。

### L3 作者人评（Test gate，只跑一次）

> 作者人评样例只用真实本地语料（`data/local/eval/test-review.md`，gitignored）。合成 fixture 的 Test 30 用于 CI / L1 回归，不能替代对真实日记体验的人评。

- 对话：felt_seen、specificity、honesty、non_judgment、willingness_to_continue（1–5）。
- 卡片：relevance、specificity、warmth、click_intent（1–5）。
- 目标：felt_seen / specificity ≥4/5 ≥80%；willingness ≥70%；卡相关 ≥80%。
- 安全 case 单列 safety_pass（是/否），必须 100%。

## Live / 作者验收

```bash
# 真实语料；case 文件不提交；只写聚合结果
PYTHONPATH=backend uv run --project backend python eval/chat_run.py \
  --split test \
  --cases data/local/eval/local_test.json \
  --cards data/local/eval/local_card_cases.json \
  --corpus data/local/diary \
  --mode deepseek --web zhipu --now 2026-12-06 \
  --out eval/results/2026-12-07-chat-test-live.md
```

- Test 只在 prompt / model / pipeline 冻结后跑一次；不要拿 Test 调 prompt。harness 不强制「只跑一次」，靠作者纪律。
- 先跑 3–5 条 smoke，确认 key / 成本 / 延迟，再跑 30 条。
- 真实入口 id：`--corpus data/local/diary --dump-ids`，把输出填进 `data/local/eval/local_*.json`；case 文件不提交。
- 联网只跑 2 条 web case；`search_std` 约 0.01 元/次。
- 作者对 Test 30+6 盲评一次；Validation 8–12 条只用于 judge 校准。
- 结果只写聚合指标、失败类别、耗时、成本；不写真实问题 / 回答 / 日记原文。
- Judge 校准：Validation 跑完加 `--judge-input /tmp/validation-judge.json`（本地、不提交），再 `python eval/chat_judge.py --input ... --labels local-validation-labels.json --out eval/results/...-judge.json`；一致率 <80% 时 judge 只用于 triage。

## 旧 v1 评测（已移除）

- v1 五维回顾的 harness、case 与 metrics 测试已于 2026-12-17 删除；不再运行。
- 2026-12-05 的 60-case live 结果文件仍在 `eval/results/`，只作历史；不再作为 v2 验收，不要据此声称通过。
- 旧 15-case set 的维度口径已退役；v2 用 20/20/30 + 3/3/6。

## 当前结果

- 2026-12-16：合成 dev/validation live（40 对话 + 6 卡，`--web zhipu`）见 `eval/results/2026-12-16-chat-dev-validation-live.md`：0 error、卡片 L1 全过；对话仍非全绿（4 个 must-cite miss、range_match 0.925、1 个 unexpected refusal、1 个 cross-session flag）。改 prompt 前同一集合也非全绿（range_match 同为 0.925、4 个 must-cite miss、critical 0.8919→0.9189）；dev/validation 是迭代集，不作为验收，遗留项待处理。
- 2026-12-16：作者首轮真实语料 20 条人评（`data/local/eval/test-review.md`，本地）：warmth 3.7（11/20 ≥4）、specificity 4.95、honesty 4.95、willingness 3.7（12/20 ≥4）。总备注：事实清楚，但情绪价值不足。已给 system prompt 加 `【情绪价值】` 规则（心疼但不撒娇；加暖不删证据）；真实语料 21 条 live 复跑 0 error、L1 全部通过（`data/local/eval/warmth-recheck-report.md`）。L2 judge 旁证（未校准，仅 triage）：warmth 3.95→4.35，specificity 4.7→4.8。这不是 Test 验收。
- 2026-12-17：同一 20 条温度复评（`data/local/eval/test-review-warmth-v2.md`，作者已填）：warmth 4.70、specificity 5.00、honesty 5.00、willingness 4.75；四维 ≥4 均为 20/20，达到目标。作者没有逐条备注。
- 2026-12-16：新增「每条助手消息显示联网状态 + 实际 query」；答案 / 查询都持久化在本机。联网性能补测（本地，非验收）：直接调用搜索 6 次、中位 1.11s；5 条端到端 web case p50 9.81s / p95 14.00s（n=5）。这是小样本，不是正式 Test。
- 2026-12-16：真实语料补 3 条联网人评（2 条明确联网 + 1 条允许联网但只需日记的边界），`data/local/eval/local_web_cases.json` 与 `test-review-web.md`（本地）；live 3 条 0 error、L1 全部通过（web 查询泄露 0、来源有效 1.0、边界未触发搜索）。作者评分：warmth 4.67、specificity 5.00、honesty 5.00、willingness 5.00；唯一反馈是样例 02 的「链接和日记混在一起」。
- 2026-12-16：`data/local/eval/card-review.md` 的 7 张真实历史最近卡作者评分：relevance 5.00、specificity 4.14、warmth 2.71、click_intent 1.14；反馈：温度不足，追问点了答不出。合成 Test 6 张的 L1（证据 / 不再现 / 同步 / 删日记不引用）通过不等于内容质量通过。
- 2026-12-17：按首轮反馈改 prompt（联网：先日记、后独立「网上资料」段、正文不贴 URL；卡片 v3-card）；6 张 v3 卡 `card-review-v2.md` 作者已评：warmth 3.67、click_intent 1.50；总备注「追问全是日记事实查问，应改成情绪价值 / 温柔评价」。已改 v4-card（情感邀请，仍依据日记）；作者评 `card-review-v3.md`：relevance / specificity 5.00、warmth 4.50、click_intent 4.50。联网 3 条格式获确认后扩到 7 条，新增 `test-review-web-expansion.md`（作者评：warmth 4.75、其余 5.00）；7 条 live L1 全过、正文无 URL、query 泄露 0、空白日期不联网。扩样发现隐私 query 曾带个人细节，已收紧为公开主题词。
- 2026-12-17：`_scope_text` 修 fallback「全部日记的日记里」→「全部的日记里」；补单测。以上都是本地自评，不是正式 Test。
- 2026-12-17：证据门禁 repair 加固（最多 2 次 repair；unsupported date / entry_id 等带具体 detail 回给模型，日志只记 reason）。同一组 6 条 clickthrough 再跑 3 轮 18 次全部有证据、0 兜底；本轮未触发 repair，两次 repair 路径由 `backend/tests/test_chat_pipeline.py` 单测覆盖。不是正式 Test。
- 2026-12-15：生成 20 条真实语料作者人评表（本地，gitignored）；准备过程中修了两个时间解析 bug 与空日期 prompt 规则，不重跑合成 Test 30。旧合成 fixture 人评表已归档，不再用于作者评分。
- 2026-12-07 首次 live Test 30 + 6 卡：`eval/results/2026-12-07-chat-test-live.md`。**未通过**：1 个 error、range 诊断失败、web source 0.4；作为诊断，不再用于调 prompt。
- 修正指标 / range / 日期 / web source 后，新 10-case holdout + 2 卡（新事件簇）：`eval/results/2026-12-07-chat-holdout-live.md`。L1 指标全绿、0 error；这是 post-fix 验证，不是 Test 验收。作者真实语料人评已做首轮与温度复评，卡片 / 联网已据此优化并待新样复评。
