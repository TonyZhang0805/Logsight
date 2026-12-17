# 2026-12-05 live eval coverage analysis（v1 历史）

> **历史（2026-12-07 起）**：v1 五维回顾的 60-case / 15-case 口径已退役（对应 harness 与 case 已于 2026-12-17 移除），不再是 v2 验收。本文只解释 v1 的覆盖率假象与成本，不要据此声称 v2 评测通过。v2 用 30 条对话 + 6 张卡，见 [`eval/README.md`](../../eval/README.md) 与 [v2 设计 §8](../superpowers/specs/2026-12-07-chat-recall-design.md)。

## What ran

- 60 dev cases / 3 snapshots / 10-entry anonymised sample, real `deepseek-flash`.
- 60/60 reviews succeeded; 479 insights; 1503/1503 exact evidence quotes.
- must-catch coverage: **55.00% (60/112)**, below the 80% gate; 0 must-not-claim violations.
- cost estimate: ~$7.92; p95 17.5s.
- Report: `eval/results/2026-12-05-133513-live.md`.

## Important: the 60-case coverage number is not a clean acceptance measurement

The 60 cases are **4 variants per dimension per snapshot** (3 snapshots × 5 dimensions × 4 variants). The review pipeline emits **one insight per dimension per review** (quota 3/2/1/1/1). The four variants at the same snapshot have **disjoint expectations**:

| snapshot | dimension | case | must-catch |
|---|---|---|---|
| 2026-08-15 | mood | mood-fatigue | 球赛, 凌晨两点, 困 |
| 2026-08-15 | mood | mood-end | 解脱, 空 |
| 2026-08-15 | mood | mood-job | 心动, 什么都不会 |
| 2026-08-15 | mood | mood-social | 怕, 插不上话 |

A single mood insight cannot be expected to cover four unrelated arcs; the same holds for memory/life-plan variants. The 55% is therefore **partly a case-schema artifact**, not solely model quality. It is still a real failing number for the exploratory set; do not quote it as the product's acceptance score.

## Corrected acceptance set

`eval/cases_acceptance.json` has **15 cases** (3 snapshots × 5 dimensions, one per dimension) with 28 core labels. The review quota then matches the number of cases in each dimension. Validate without spending API calls:

```bash
cd backend
uv run python ../eval/live.py \
  --cases ../eval/cases_acceptance.json \
  --split acceptance --limit 0 --dry-run
```

Run live only after M1 feedback and after the insight prompt/label review:

```bash
cd backend
uv run python ../eval/live.py \
  --cases ../eval/cases_acceptance.json \
  --split acceptance --limit 0
```

The 60-case set stays as **exploratory breadth**, not the gate. Name it that way in reports.

## What is actually established

- Evidence gate: strong; 1503/1503 exact quotes, 0 violations, 0 failed reviews.
- Latency: p95 17.5s for the sample; real-corpus reviews are larger.
- Cost: ~$7.92 for 60 reviews; token-derived estimate.
- Coverage: not interpretable as an acceptance pass until the 15-case set is run.
- Judge/usefulness/change accuracy: still `n/a`; no author labels or calibrated judge.

## Next

1. M1 author review (UI link; 8 insights / 38 evidence).
2. Error analysis on the 15 acceptance cases; adjust insight prompt/labels only where the product bar requires it.
3. Judge calibration against author labels.
4. M3/M5 author reviews.
5. Final v1.1 PR with both reports and the structural caveat.

Do not run the full 60-case live set again before the acceptance set is meaningful; it is expensive and does not answer the acceptance question.
