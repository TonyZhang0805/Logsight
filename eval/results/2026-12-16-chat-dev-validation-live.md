# Logsight chat-recall eval (deepseek)

- Date: 2026-12-16T14:50:45.399620+00:00
- Splits: dev, validation
- Now: 2026-12-06T12:00:00+00:00
- Source: fixture:eval/chat_fixture.json
- Mode: deepseek / web zhipu
- Cases: 40 (0 errors)

## Deterministic L1 metrics

| metric | value | target |
|---|---:|---:|
| evidence_valid | 1.0 | 1.0 |
| date_consistent | 1.0 | 0.95 |
| critical_must_cite | 0.9189 | 1.0 |
| noncritical_must_cite | 0.5 | 0.9 |
| must_not_claim_violations | 0 | 0 |
| refusal_correct | 0.75 | 1.0 |
| range_violations | 0 | 0 |
| range_match | 0.925 | 1.0 |
| web_leak_violations | 0 | 0 |
| web_source_valid | 1.0 | 1.0 |
| web_required_met | 1.0 | 1.0 |

- Latency p50 / p95 / max: 4905.8 / 10153.6 / 12271.2 ms
- Cost median / total: $0.000649 / $0.02788
- Must-cite misses: 4
- Cross-session claim flags: 1
- Unexpected refusals: 1

## Card checks

| metric | value | target |
|---|---:|---:|
| card_evidence_valid | 1.0 | 1.0 |
| card_duplicates | 0 | 0 |
| card_sync | 1.0 | 1.0 |
| card_deleted_entry_citations | 0 | 0 |

- Cards: 6 (0 errors); scenarios: backdate, delete, edit, multi-entry, new, sparse

## Failure categories (ids only)

- `dev-mood-01`: must_cite, range_mismatch
- `dev-mood-02`: must_cite, range_mismatch
- `dev-multi-turn-01`: must_cite
- `val-multi-turn-01`: must_cite, unexpected_refusal, range_mismatch

## Card failure categories (ids only)

- none

## Caveats

- Mock runs are a harness smoke test, not a quality pass. Live Test + author review are the gate.
- Test is frozen: run it once, do not tune prompts on it. Report sample sizes, not per-category precision.
- Results contain aggregate metrics and failure ids only; no diary text, questions, or answers.
