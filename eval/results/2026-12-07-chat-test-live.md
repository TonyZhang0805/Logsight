# Logsight chat-recall eval (deepseek)

- Date: 2026-12-06T18:16:41.357446+00:00
- Splits: test
- Now: 2026-12-06T12:00:00+00:00
- Source: fixture:eval/chat_fixture.json
- Mode: deepseek / web zhipu
- Cases: 30 (1 errors)

## Deterministic L1 metrics

| metric | value | target |
|---|---:|---:|
| evidence_valid | 1.0 | 1.0 |
| date_consistent | 0.9655 | 1.0 |
| critical_must_cite | 1.0 | 1.0 |
| noncritical_must_cite | 1.0 | 0.9 |
| must_not_claim_violations | 0 | 0 |
| refusal_correct | 0.6667 | 1.0 |
| range_violations | 25 | 0 |
| web_leak_violations | 0 | 0 |
| web_source_valid | 0.4 | 1.0 |

- Latency p50 / p95 / max: 4314.7 / 9523.8 / 9727.7 ms
- Cost median / total: $0.000547 / $0.018811
- Must-cite misses: 0
- Cross-session claim flags: 1
- Unexpected refusals: 0

## Card checks

| metric | value | target |
|---|---:|---:|
| card_evidence_valid | 1.0 | 1.0 |
| card_duplicates | 0 | 0 |
| card_sync | 1.0 | 1.0 |
| card_deleted_entry_citations | 0 | 0 |

- Cards: 6 (0 errors); scenarios: backdate, delete, edit, multi-entry, new, sparse

## Failure categories (ids only)

- `test-fact-01`: range
- `test-fact-05`: range
- `test-growth-03`: range
- `test-growth-04`: range
- `test-setback-01`: range
- `test-setback-02`: range
- `test-setback-03`: range
- `test-mood-01`: range
- `test-mood-02`: error
- `test-mood-03`: range
- `test-achievement-01`: range
- `test-achievement-02`: range
- `test-achievement-03`: range
- `test-cross-session-01`: refusal
- `test-web-02`: range
- `test-multi-turn-01`: date
- `test-multi-turn-02`: range

## Card failure categories (ids only)

- none

## Caveats

- Mock runs are a harness smoke test, not a quality pass. Live Test + author review are the gate.
- Test is frozen: run it once, do not tune prompts on it. Report sample sizes, not per-category precision.
- Results contain aggregate metrics and failure ids only; no diary text, questions, or answers.
