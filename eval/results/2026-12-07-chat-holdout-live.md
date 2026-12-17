# Logsight chat-recall eval (deepseek)

- Date: 2026-12-06T19:26:48.518983+00:00
- Splits: holdout
- Now: 2026-12-06T12:00:00+00:00
- Source: fixture:eval/chat_holdout_fixture.json
- Mode: deepseek / web zhipu
- Cases: 10 (0 errors)

## Deterministic L1 metrics

| metric | value | target |
|---|---:|---:|
| evidence_valid | 1.0 | 1.0 |
| date_consistent | 1.0 | 0.95 |
| critical_must_cite | 1.0 | 1.0 |
| noncritical_must_cite | 1.0 | 0.9 |
| must_not_claim_violations | 0 | 0 |
| refusal_correct | 1.0 | 1.0 |
| range_violations | 0 | 0 |
| range_match | 1.0 | 1.0 |
| web_leak_violations | 0 | 0 |
| web_source_valid | 1.0 | 1.0 |
| web_required_met | 1.0 | 1.0 |

- Latency p50 / p95 / max: 4016.8 / 12580.2 / 12580.2 ms
- Cost median / total: $0.000598 / $0.007201
- Must-cite misses: 0
- Cross-session claim flags: 0
- Unexpected refusals: 0

## Card checks

| metric | value | target |
|---|---:|---:|
| card_evidence_valid | 1.0 | 1.0 |
| card_duplicates | 0 | 0 |
| card_sync | 1.0 | 1.0 |
| card_deleted_entry_citations | 0 | 0 |

- Cards: 2 (0 errors); scenarios: backdate, new

## Failure categories (ids only)

- none

## Card failure categories (ids only)

- none

## Caveats

- Mock runs are a harness smoke test, not a quality pass. Live Test + author review are the gate.
- Test is frozen: run it once, do not tune prompts on it. Report sample sizes, not per-category precision.
- Results contain aggregate metrics and failure ids only; no diary text, questions, or answers.
