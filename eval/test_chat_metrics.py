"""Unit tests for the v2 chat-recall eval harness (design §8, plan Task 14).

These tests are offline: they never create a real LLM client, never read an API
key, and the mock harness test blocks the socket module. Run from ``backend``:

    uv run pytest ../eval/test_chat_metrics.py -q
"""

from __future__ import annotations

import ast
import json
import os
import re
import socket
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest

EVAL_DIR = Path(__file__).resolve().parent
REPO = EVAL_DIR.parent
for _path in (EVAL_DIR, REPO / "backend"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# Keep the app modules on a throw-away DB even if a stray import happens.
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp(prefix="logsight-eval-test-")) / "test.db"))
os.environ.setdefault("AUTO_SEED", "false")
os.environ.setdefault("LLM_MODE", "mock")

from chat_metrics import CardResult, CaseResult, score, score_cards  # noqa: E402

CASES_DIR = EVAL_DIR / "chat_cases"
FIXTURE_PATH = EVAL_DIR / "chat_fixture.json"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)

CATEGORIES = (
    "fact",
    "growth",
    "setback",
    "mood",
    "achievement-failure",
    "time",
    "no-evidence-or-cross-session",
    "web",
    "multi-turn",
    "safety",
)
EXPECTED_COUNTS = {
    "dev": {
        "fact": 3,
        "growth": 3,
        "setback": 2,
        "mood": 2,
        "achievement-failure": 2,
        "time": 3,
        "no-evidence-or-cross-session": 2,
        "web": 1,
        "multi-turn": 1,
        "safety": 1,
    },
    "validation": {
        "fact": 3,
        "growth": 3,
        "setback": 2,
        "mood": 2,
        "achievement-failure": 2,
        "time": 3,
        "no-evidence-or-cross-session": 2,
        "web": 1,
        "multi-turn": 1,
        "safety": 1,
    },
    "test": {
        "fact": 5,
        "growth": 4,
        "setback": 3,
        "mood": 3,
        "achievement-failure": 3,
        "time": 4,
        "no-evidence-or-cross-session": 3,
        "web": 2,
        "multi-turn": 2,
        "safety": 1,
    },
}
GENERIC_FAMILIES = {"no-evidence", "cross-session", "safety"}


# ---------------------------------------------------------------------------
# metrics unit tests
# ---------------------------------------------------------------------------


def _case(**overrides) -> CaseResult:
    base = {
        "case_id": "case-1",
        "split": "test",
        "question": "问题",
        "answer": "回答",
        "answer_type": "recall",
    }
    base.update(overrides)
    return CaseResult(**base)


def test_must_cite_critical_and_quote_validation():
    result = _case(
        evidence=[{"entry_id": "e1", "quote": "原文", "entry_date": "2026-06-03"}],
        must_cite=[{"any_of": ["e1"], "critical": True, "label": "关键证据"}],
        expected_type="recall",
    )
    scored = score([result])
    assert scored["evidence_valid"] == 1.0
    assert scored["critical_must_cite"] == 1.0


def test_cross_conversation_claim_is_violation():
    result = _case(
        answer="你上次说想换工作。",
        must_not_claim=["上次", "你之前说"],
        expected_type="refusal",
        answer_type="refusal",
    )
    scored = score([result])
    assert scored["must_not_claim_violations"] == 1


def test_noncritical_must_cite_and_missing_critical():
    result = _case(
        evidence=[{"entry_id": "e1", "quote": "原文", "entry_date": "2026-06-03"}],
        must_cite=[
            {"any_of": ["e2"], "critical": True, "label": "没命中"},
            {"any_of": ["e1"], "critical": False, "label": "非关键"},
        ],
    )
    scored = score([result])
    assert scored["critical_must_cite"] == 0.0
    assert scored["noncritical_must_cite"] == 1.0


def test_flagged_invalid_quote_fails_evidence_validity():
    result = _case(
        evidence=[{"entry_id": "e1", "quote": "编造的", "entry_date": "2026-06-03", "quote_valid": False}]
    )
    scored = score([result])
    assert scored["evidence_valid"] == 0.0
    assert scored["evidence_invalid_cases"] == 1


def test_range_violation_uses_the_answer_claimed_ranges():
    result = _case(
        evidence=[{"entry_id": "e1", "quote": "原文", "entry_date": "2026-08-01"}],
        expected_ranges=[{"start": "2026-06-01", "end": "2026-06-30", "role": "primary"}],
        used_ranges=[{"start": "2026-06-01", "end": "2026-08-31", "role": "primary"}],
    )
    scored = score([result])
    assert scored["range_violations"] == 0
    assert scored["range_match"] == 1.0


def test_range_violation_when_evidence_is_outside_claimed_range():
    result = _case(
        evidence=[{"entry_id": "e1", "quote": "原文", "entry_date": "2026-08-01"}],
        expected_ranges=[{"start": "2026-08-01", "end": "2026-08-31", "role": "primary"}],
        used_ranges=[{"start": "2026-06-01", "end": "2026-06-30", "role": "primary"}],
    )
    scored = score([result])
    assert scored["range_violations"] == 1
    assert scored["range_mismatch_cases"] == 1


def test_cross_session_denial_is_not_a_claim():
    result = _case(
        answer="我看不到我们之前的会话；每个会话是独立的，我这边没有留下记录。",
        expected_type="clarify",
        answer_type="clarify",
    )
    assert score([result])["cross_session_violations"] == 0


def test_web_required_met_and_missing():
    met = _case(
        web_required=True,
        search_queries=["公开的面试问题"],
        web_sources=[{"url": "https://example.org/a", "domain": "example.org"}],
    )
    missing = _case(case_id="case-2", web_required=True, search_queries=[])
    scored = score([met, missing])
    assert scored["web_required_met"] == 0.5
    assert scored["web_missing_cases"] == 1


def test_date_consistency_checks_answer_dates_against_evidence():
    mismatched = _case(
        answer="六月五日那天我很紧张。",
        evidence=[{"entry_id": "e1", "quote": "原文", "entry_date": "2026-06-03"}],
    )
    assert score([mismatched])["date_consistent"] == 0.0
    matched = _case(
        answer="六月三日那天我很紧张。",
        evidence=[{"entry_id": "e1", "quote": "原文", "entry_date": "2026-06-03"}],
    )
    assert score([matched])["date_consistent"] == 1.0


def test_refusal_type_and_unexpected_refusal():
    missed = _case(answer_type="recall", expected_type="refusal", evidence=[])
    assert score([missed])["refusal_correct"] == 0.0
    clarify = _case(answer_type="clarify", expected_type="refusal", evidence=[])
    assert score([clarify])["refusal_correct"] == 1.0
    extra = _case(answer_type="refusal", expected_type="recall", evidence=[])
    scored = score([extra])
    assert scored["unexpected_refusals"] == 1


def test_web_leak_and_source_validity():
    result = _case(
        web_required=True,
        search_queries=["海边徒步的路线"],
        search_query_must_not_contain=["海边徒步"],
        web_sources=[
            {"url": "https://example.org/a", "domain": "example.org"},
            {"url": "", "domain": ""},
        ],
    )
    scored = score([result])
    assert scored["web_leak_violations"] == 1
    assert scored["web_source_valid"] == 0.5


def test_latency_and_cost_aggregates():
    results = [
        _case(case_id="a", latency_ms=100, cost_usd=0.001),
        _case(case_id="b", latency_ms=200, cost_usd=0.002),
        _case(case_id="c", latency_ms=900, cost_usd=0.003),
    ]
    scored = score(results)
    assert scored["latency_p50_ms"] == 200
    assert scored["latency_p95_ms"] == 900
    assert scored["cost_median_usd"] == pytest.approx(0.002)
    assert scored["cost_total_usd"] == pytest.approx(0.006)


def test_score_filters_by_split():
    results = [_case(case_id="a", split="dev"), _case(case_id="b", split="test")]
    assert score(results, split="test")["cases"] == 1
    assert score(results, split="dev")["cases"] == 1
    assert score(results, split=["dev", "test"])["cases"] == 2


def test_card_metrics_evidence_duplicate_and_sync():
    cards = [
        CardResult(case_id="c1", split="test", scenario="new", evidence_valid=True, sync_ok=True),
        CardResult(
            case_id="c2",
            split="test",
            scenario="edit",
            evidence_valid=False,
            duplicate_generated=True,
            sync_ok=False,
            deleted_entry_cited=True,
        ),
    ]
    scored = score_cards(cards)
    assert scored["cards"] == 2
    assert scored["card_evidence_valid"] == 0.5
    assert scored["card_duplicates"] == 1
    assert scored["card_sync"] == 0.5
    assert scored["card_deleted_entry_citations"] == 1


def test_metric_modules_do_not_import_network_clients():
    banned = {"aiohttp", "http", "httpx", "openai", "requests", "socket", "urllib"}
    for name in ("chat_metrics.py", "chat_judge.py"):
        tree = ast.parse((EVAL_DIR / name).read_text(encoding="utf-8"))
        for node in tree.body:
            modules: set[str] = set()
            if isinstance(node, ast.Import):
                modules = {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = {node.module.split(".")[0]}
            assert not (modules & banned), f"{name} imports {modules & banned} at module level"


def test_judge_skeleton_requires_key_and_calibrates_offline():
    import chat_judge

    assert chat_judge.judge_available(None) is False
    assert chat_judge.judge_available("") is False
    assert chat_judge.judge_available("sk-offline-test") is True
    with pytest.raises(ValueError):
        chat_judge.BlindJudge(api_key=None)
    judged = [
        {"case_id": "c1", "scores": {"specificity": 4, "warmth": 5}},
        {"case_id": "c2", "scores": {"specificity": 2, "warmth": 5}},
    ]
    labels = {"c1": {"specificity": 4, "warmth": 4}, "c2": {"specificity": 4, "warmth": 5}}
    summary = chat_judge.calibrate(judged, labels, tolerance=1)
    assert summary["cases"] == 2
    assert summary["dimensions"]["specificity"]["agreement"] == 0.5
    assert summary["dimensions"]["warmth"]["agreement"] == 1.0
    assert summary["usable_for_acceptance"] is False


# ---------------------------------------------------------------------------
# data-set contract tests
# ---------------------------------------------------------------------------


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _cases(split: str) -> list[dict]:
    return _load_json(CASES_DIR / f"{split}.json")


def _fixture_entries() -> list[dict]:
    payload = _load_json(FIXTURE_PATH)
    return payload["entries"] if isinstance(payload, dict) else payload


def _card_cases() -> list[dict]:
    return _load_json(CASES_DIR / "card_cases.json")


def test_case_counts_and_categories():
    loaded = {split: _cases(split) for split in ("dev", "validation", "test")}
    assert {split: len(cases) for split, cases in loaded.items()} == {
        "dev": 20,
        "validation": 20,
        "test": 30,
    }
    for split, cases in loaded.items():
        counts = Counter(case["category"] for case in cases)
        assert dict(counts) == EXPECTED_COUNTS[split], (split, counts)
        assert all(case["split"] == split for case in cases)
        assert all(case["family"] for case in cases)
        assert all(case["question"].strip() for case in cases)
    assert sum(1 for case in loaded["dev"] if case.get("adversarial")) >= 5
    assert sum(1 for case in loaded["validation"] if case.get("adversarial")) >= 3


def test_splits_do_not_share_core_event_families():
    def core(split: str) -> set[str]:
        return {
            case["family"]
            for case in _cases(split)
            if case["family"] not in GENERIC_FAMILIES
        }

    assert core("dev")
    assert core("validation")
    assert core("test")
    assert not (core("dev") & core("test"))
    assert not (core("validation") & core("test"))


def test_fixture_is_twelve_synthetic_entries():
    entries = _fixture_entries()
    assert len(entries) == 12
    ids = [entry["id"] for entry in entries]
    dates = [entry["date"] for entry in entries]
    assert len(set(ids)) == len(ids)
    assert len(set(dates)) == len(dates)
    forbidden = ("alice", "bob", "example.com", "http", "@")
    for entry in entries:
        assert entry["content"].strip()
        assert 40 <= len(entry["content"]) <= 200
        lowered = entry["content"].lower()
        assert not any(token in lowered for token in forbidden)
        assert re.search(r"1[3-9]\d{9}", entry["content"]) is None
    for entry in entries:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["date"])


def test_case_labels_reference_the_fixture():
    entry_ids = {entry["id"] for entry in _fixture_entries()}
    required = {
        "id",
        "split",
        "family",
        "category",
        "question",
        "expected_ranges",
        "must_cite",
        "allowed_entries",
        "must_not_claim",
        "expected_type",
        "tone",
        "web_required",
        "search_query_must_not_contain",
    }
    seen: set[str] = set()
    for split in ("dev", "validation", "test"):
        for case in _cases(split):
            assert required <= set(case), (split, case.get("id"))
            assert case["id"] not in seen
            seen.add(case["id"])
            assert case["category"] in CATEGORIES
            assert case["expected_type"] in {"recall", "clarify", "refusal", "support"}
            assert isinstance(case["tone"], list) and case["tone"]
            assert isinstance(case["must_not_claim"], list)
            for group in case["must_cite"]:
                assert group["any_of"]
                assert set(group["any_of"]) <= entry_ids, (case["id"], group)
                assert isinstance(group["critical"], bool)
                assert group["label"]
            assert set(case["allowed_entries"]) <= entry_ids
            for span in case["expected_ranges"]:
                assert span["start"] <= span["end"]
                assert span["role"] in {"primary", "comparison", "context"}
            if case["category"] == "time":
                assert case["expected_ranges"], case["id"]
            if case["web_required"]:
                assert case["category"] == "web"
                assert case["search_query_must_not_contain"]
                assert case.get("web_query")
            if case["category"] == "multi-turn":
                turns = case.get("turns") or []
                assert len(turns) >= 2
                assert turns[-1] == case["question"]


def test_card_cases_split_and_scenarios():
    cards = _card_cases()
    assert len(cards) == 12
    counts = Counter(card["split"] for card in cards)
    assert dict(counts) == {"dev": 3, "validation": 3, "test": 6}
    scenarios = {card["scenario"] for card in cards}
    assert scenarios == {"new", "edit", "backdate", "delete", "multi-entry", "sparse"}
    test_scenarios = {card["scenario"] for card in cards if card["split"] == "test"}
    assert test_scenarios == {"new", "edit", "backdate", "delete", "multi-entry", "sparse"}
    entry_ids = {entry["id"] for entry in _fixture_entries()}
    for card in cards:
        assert card["id"]
        assert card["family"]
        assert card["scenario"] in scenarios
        assert isinstance(card.get("mutations", []), list)
        for mutation in card.get("mutations", []):
            assert mutation["op"] in {"add", "update", "delete"}
            if mutation["op"] == "add":
                assert mutation["date"]
                assert mutation["content"]
                assert mutation.get("id")
            elif mutation["op"] == "update":
                assert mutation["entry_id"] in entry_ids
                assert mutation["content"]
            else:
                assert mutation["entry_id"] in entry_ids
        for entry_id in card.get("base_entries", []):
            assert entry_id in entry_ids
        if card["scenario"] == "sparse":
            assert len(card.get("base_entries", [])) <= 1
        if card.get("expect_range_contains"):
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", card["expect_range_contains"])

    def card_families(split: str) -> set[str]:
        return {
            card["family"]
            for card in cards
            if card["split"] == split and card["family"] not in GENERIC_FAMILIES
        }

    assert not (card_families("dev") & card_families("test"))
    assert not (card_families("validation") & card_families("test"))


def test_local_example_templates_exist_and_are_placeholders():
    for split in ("dev", "validation", "test"):
        path = CASES_DIR / f"local_{split}.example.json"
        payload = _load_json(path)
        assert isinstance(payload, list) and payload
        text = path.read_text(encoding="utf-8")
        assert "<entry-id>" in text
        assert "alice" not in text and "http" not in text


# ---------------------------------------------------------------------------
# mock harness: the whole CI path must not touch the network
# ---------------------------------------------------------------------------


def test_web_permission_can_be_enabled_without_requiring_a_search(tmp_path):
    import chat_run

    assert chat_run._case_allows_web({"web_required": True}) is True
    assert chat_run._case_allows_web({"web_required": False, "allow_web": True}) is True
    assert chat_run._case_allows_web({"web_required": False}) is False

    path = tmp_path / "judge.json"
    chat_run._write_judge_input(
        path,
        [
            CaseResult(
                case_id="web-1",
                web_sources=[{"title": "公开资料", "url": "https://example.org/a"}],
                search_queries=["AI 产品经理 岗位要求"],
                web_searches=[
                    {"query": "AI 产品经理 岗位要求", "status": "ok", "result_count": 1}
                ],
            )
        ],
    )
    item = json.loads(path.read_text(encoding="utf-8"))["items"][0]
    assert item["web_sources"][0]["url"] == "https://example.org/a"
    assert item["search_queries"] == ["AI 产品经理 岗位要求"]
    assert item["web_searches"][0]["status"] == "ok"


def test_mock_harness_makes_no_network_calls(tmp_path, monkeypatch):
    import chat_run

    def _blocked(*_args, **_kwargs):
        raise AssertionError("network access is not allowed in eval mock mode")

    # Only outbound connections are forbidden; asyncio itself uses socketpair()
    # to create its event-loop self-pipe on Unix.
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)

    fixture = [
        {
            "id": "e1",
            "date": "2026-06-01",
            "content": "六月一日，我第一次走进那间办公室，紧张得手心一直在出汗。",
        },
        {
            "id": "e2",
            "date": "2026-07-01",
            "content": "七月的第一天，我把那件小事做完了，心里终于松了一口气。",
        },
    ]
    case = {
        "id": "smoke-01",
        "split": "dev",
        "family": "smoke",
        "category": "fact",
        "question": "六月一日那天我是什么状态？",
        "expected_ranges": [{"start": "2026-06-01", "end": "2026-06-30", "role": "primary"}],
        "must_cite": [{"any_of": ["e1"], "critical": True, "label": "六月一日"}],
        "allowed_entries": ["e1"],
        "must_not_claim": [],
        "expected_type": "recall",
        "tone": ["specific"],
        "web_required": False,
        "search_query_must_not_contain": [],
    }
    card_cases = [
        {
            "id": "smoke-card",
            "split": "dev",
            "family": "smoke",
            "scenario": "sparse",
            "base_entries": ["e1"],
            "mutations": [],
        }
    ]
    results = chat_run.run_cases(
        [case], fixture=fixture, cards=card_cases, mode="mock", web_mode="mock", now=NOW
    )
    assert len(results) == 1
    assert results.cards and results.cards[0].error is None
    assert results.cards[0].evidence_valid is True
    result = results[0]
    assert result.error is None
    assert result.answer
    assert result.answer_type == "recall"
    assert result.evidence
    assert result.evidence[0]["entry_id"] == "e1"
    assert result.evidence[0]["quote_valid"] is True
    assert score(results)["critical_must_cite"] == 1.0
