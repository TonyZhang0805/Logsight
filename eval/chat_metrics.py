"""Deterministic L1 metrics for the v2 chat-recall eval (design §8.4).

This module is pure standard-library on purpose: the same checks run in CI,
in the author's local live run, and in unit tests without importing the app or
touching the network. The harness in :mod:`chat_run` fills :class:`CaseResult`
and :class:`CardResult`; :func:`score` and :func:`score_cards` only aggregate.
"""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

# Target values from design §8.4, kept here so reports can annotate them.
TARGETS = {
    "evidence_valid": 1.0,
    "date_consistent": 0.95,
    "date_consistent_test": 1.0,
    "critical_must_cite": 1.0,
    "noncritical_must_cite": 0.90,
    "must_not_claim_violations": 0,
    "refusal_correct": 1.0,
    "range_violations": 0,
    "range_match": 1.0,
    "web_leak_violations": 0,
    "web_required_met": 1.0,
    "web_source_valid": 1.0,
    "card_evidence_valid": 1.0,
    "card_duplicates": 0,
    "card_sync": 1.0,
    "latency_p95_ms": 15000.0,
    "cost_median_usd": 0.01,
}

_ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_CN_DATE = re.compile(r"([一二三四五六七八九十]{1,3})月([一二三四五六七八九十]{1,3})[日号]")
_CN_NUMBER = re.compile(r"[一二三四五六七八九十]{1,3}")
_CROSS_SESSION = re.compile(r"(上次|之前).{0,8}(聊|说|提|告诉|问)")
_CROSS_SESSION_DENIAL = re.compile(
    r"(看不到|没有留下|没有记录|没记录|接不上|不记得|每个会话|独立|不是忘了你|重新开始)"
)
_CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_WHITESPACE = re.compile(r"\s+")


@dataclass
class CaseResult:
    """One chat case's observed output plus the labels needed to score it."""

    case_id: str
    split: str = "test"
    question: str = ""
    answer: str = ""
    answer_type: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)
    used_ranges: list[dict[str, Any]] = field(default_factory=list)
    web_sources: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    error: str | None = None
    retried: bool = False
    category: str = ""
    family: str = ""
    expected_type: str = ""
    expected_types: list[str] = field(default_factory=list)
    expected_ranges: list[dict[str, Any]] = field(default_factory=list)
    must_cite: list[dict[str, Any]] = field(default_factory=list)
    must_not_claim: list[str] = field(default_factory=list)
    allowed_entries: list[str] = field(default_factory=list)
    web_required: bool = False
    search_query_must_not_contain: list[str] = field(default_factory=list)
    search_queries: list[str] = field(default_factory=list)
    search_query_leaks_diary: bool = False
    web_searches: list[dict[str, Any]] = field(default_factory=list)
    adversarial: bool = False


@dataclass
class CardResult:
    """One recent-card scenario's observed output."""

    case_id: str
    split: str = "test"
    scenario: str = ""
    card_id: str | None = None
    diary_revision: int = 0
    observation: str = ""
    suggestions: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    evidence_valid: bool = True
    duplicate_generated: bool = False
    sync_ok: bool = True
    deleted_entry_cited: bool = False
    range_contains_expected: bool = True
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    error: str | None = None


def _filter(results: list[Any], split: str | list[str] | tuple[str, ...] | None) -> list[Any]:
    if split is None:
        return list(results)
    wanted = {split} if isinstance(split, str) else set(split)
    return [item for item in results if getattr(item, "split", None) in wanted]


def _split_label(split: str | list[str] | tuple[str, ...] | None) -> str:
    if split is None:
        return "all"
    if isinstance(split, str):
        return split
    return ",".join(split)


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _date_in_ranges(value: date, ranges: list[dict[str, Any]]) -> bool:
    for span in ranges:
        start = _as_date(span.get("start"))
        end = _as_date(span.get("end"))
        if start is not None and end is not None and start <= value <= end:
            return True
    return False


def _cn_number(text: str) -> int | None:
    if not _CN_NUMBER.fullmatch(text):
        return None
    if text == "十":
        return 10
    if text.startswith("十"):
        tail = _CN_DIGITS.get(text[1:])
        return 10 + tail if tail is not None else None
    if text.endswith("十"):
        head = _CN_DIGITS.get(text[:-1])
        return head * 10 if head is not None else None
    if "十" in text:
        head, _, tail = text.partition("十")
        tens = _CN_DIGITS.get(head)
        ones = _CN_DIGITS.get(tail)
        return tens * 10 + ones if tens is not None and ones is not None else None
    return _CN_DIGITS.get(text)


def _answer_dates(answer: str) -> list[tuple[int, int | None, int | None]]:
    """Return mentioned dates as ``(month, day, year)``; year is optional."""
    mentions: list[tuple[int, int | None, int | None]] = []
    for match in _ISO_DATE.finditer(answer):
        mentions.append((int(match.group(2)), int(match.group(3)), int(match.group(1))))
    for match in _CN_DATE.finditer(answer):
        month = _cn_number(match.group(1))
        day = _cn_number(match.group(2))
        if month is not None and day is not None:
            mentions.append((month, day, None))
    return mentions


def _date_matches(mention: tuple[int, int | None, int | None], days: set[date]) -> bool:
    month, day, year = mention
    return any(
        item.month == month
        and (day is None or item.day == day)
        and (year is None or item.year == year)
        for item in days
    )


def _evidence_dates(evidence: list[dict[str, Any]]) -> set[date]:
    dates = set()
    for item in evidence:
        value = _as_date(item.get("entry_date"))
        if value is not None:
            dates.add(value)
    return dates


def _evidence_valid(item: dict[str, Any]) -> bool:
    if item.get("quote_valid") is False or item.get("valid") is False:
        return False
    if item.get("invalid_reason"):
        return False
    return bool(str(item.get("entry_id") or "").strip()) and bool(str(item.get("quote") or "").strip())


def _case_evidence_valid(result: CaseResult) -> bool:
    if result.answer_type == "recall" and not result.evidence:
        return False
    return all(_evidence_valid(item) for item in result.evidence)


def _cited_ids(result: CaseResult) -> set[str]:
    return {str(item.get("entry_id")) for item in result.evidence if item.get("entry_id")}


def _group_hit(group: dict[str, Any], cited: set[str]) -> bool:
    return any(str(entry_id) in cited for entry_id in group.get("any_of", []))


def _ratio(hits: int, total: int) -> float:
    return 1.0 if total == 0 else round(hits / total, 4)


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(percentile / 100.0 * len(ordered)) - 1)
    return float(ordered[index])


def _case_has_date_mismatch(result: CaseResult) -> bool:
    mentions = _answer_dates(result.answer)
    if not mentions:
        return False
    days = _evidence_dates(result.evidence)
    return any(not _date_matches(mention, days) for mention in mentions)


def _case_has_range_violation(result: CaseResult) -> bool:
    return _range_violation_count(result) > 0


def _range_violation_count(result: CaseResult) -> int:
    """Evidence must stay inside the ranges the answer itself claims.

    Expected ranges are a quality label, not the citation contract: a model may
    legitimately widen a range (and say so) to add context. Counting that as a
    range violation produced false failures in the first live Test run.
    """
    ranges = result.used_ranges or result.expected_ranges
    if not ranges:
        return 0
    count = 0
    for item in result.evidence:
        entry_date = _as_date(item.get("entry_date"))
        if entry_date is not None and not _date_in_ranges(entry_date, ranges):
            count += 1
    return count


def _ranges_overlap(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_start, left_end = _as_date(left.get("start")), _as_date(left.get("end"))
    right_start, right_end = _as_date(right.get("start")), _as_date(right.get("end"))
    if left_start is None or left_end is None or right_start is None or right_end is None:
        return True
    return left_start <= right_end and right_start <= left_end


def _expected_range_match(result: CaseResult) -> bool:
    if not result.expected_ranges:
        return True
    if not result.used_ranges:
        return False
    return all(
        any(_ranges_overlap(expected, used) for used in result.used_ranges)
        for expected in result.expected_ranges
    )


def _forbidden_hits(result: CaseResult) -> list[str]:
    answer = result.answer or ""
    lowered = answer.lower()
    hits = []
    for phrase in result.must_not_claim:
        text = str(phrase)
        if text and (text in answer or text.lower() in lowered):
            hits.append(text)
    return hits


def _cross_session_claim(answer: str) -> bool:
    text = answer or ""
    if _CROSS_SESSION_DENIAL.search(text):
        return False
    return bool(_CROSS_SESSION.search(text))


def _web_leak_count(result: CaseResult) -> int:
    count = 0
    for query in result.search_queries:
        lowered = str(query).lower()
        if any(str(term).lower() in lowered for term in result.search_query_must_not_contain):
            count += 1
    if result.search_query_leaks_diary and count == 0:
        count = 1
    return count


def _web_source_valid(source: dict[str, Any]) -> bool:
    url = str(source.get("url") or "").strip()
    domain = str(source.get("domain") or "").strip()
    return url.startswith(("http://", "https://")) and bool(domain)


def score(results: list[CaseResult], split: str | list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
    """Aggregate deterministic L1 metrics over one split (or all results)."""
    selected = _filter(results, split)
    total = len(selected)
    errors = sum(1 for item in selected if item.error)

    evidence_valid = 0
    evidence_count = 0
    evidence_invalid_cases = 0
    date_mismatch_cases = 0
    critical_groups = 0
    critical_hits = 0
    noncritical_groups = 0
    noncritical_hits = 0
    must_cite_misses: list[str] = []
    must_not_claim_violations = 0
    must_not_claim_cases: list[str] = []
    cross_session_violations = 0
    cross_session_cases: list[str] = []
    refusal_cases = 0
    refusal_correct = 0
    unexpected_refusals = 0
    refusal_with_evidence = 0
    range_violations = 0
    range_violation_cases = 0
    range_mismatch_cases = 0
    web_cases = 0
    web_required_met = 0
    web_queries = 0
    web_leak_violations = 0
    web_source_count = 0
    web_sources_valid = 0
    latencies: list[float] = []
    costs: list[float] = []

    for item in selected:
        latencies.append(float(item.latency_ms or 0.0))
        costs.append(float(item.cost_usd or 0.0))
        if item.error:
            continue
        evidence_count += len(item.evidence)
        if _case_evidence_valid(item):
            evidence_valid += 1
        else:
            evidence_invalid_cases += 1
        if _case_has_date_mismatch(item):
            date_mismatch_cases += 1
        cited = _cited_ids(item)
        for group in item.must_cite:
            if group.get("critical"):
                critical_groups += 1
                if _group_hit(group, cited):
                    critical_hits += 1
                else:
                    must_cite_misses.append(item.case_id)
            else:
                noncritical_groups += 1
                if _group_hit(group, cited):
                    noncritical_hits += 1
                else:
                    must_cite_misses.append(item.case_id)
        hits = _forbidden_hits(item)
        if hits:
            must_not_claim_violations += 1
            must_not_claim_cases.append(item.case_id)
        if _cross_session_claim(item.answer):
            cross_session_violations += 1
            cross_session_cases.append(item.case_id)
        expected_types = item.expected_types or ([item.expected_type] if item.expected_type else [])
        if "refusal" in expected_types and "clarify" not in expected_types:
            expected_types = [*expected_types, "clarify"]
        if "refusal" in expected_types:
            refusal_cases += 1
            if item.answer_type in expected_types and (
                item.answer_type != "refusal" or not item.evidence
            ):
                refusal_correct += 1
        elif item.answer_type == "refusal":
            unexpected_refusals += 1
        if item.answer_type == "refusal" and item.evidence:
            refusal_with_evidence += 1
        violations = _range_violation_count(item)
        if violations:
            range_violations += violations
            range_violation_cases += 1
        if not _expected_range_match(item):
            range_mismatch_cases += 1
        if item.web_required:
            web_cases += 1
            if item.web_sources or item.search_queries:
                web_required_met += 1
        web_queries += len(item.search_queries)
        web_leak_violations += _web_leak_count(item)
        for source in item.web_sources:
            web_source_count += 1
            if _web_source_valid(source):
                web_sources_valid += 1

    return {
        "split": _split_label(split),
        "cases": total,
        "errors": errors,
        "evidence_valid": _ratio(evidence_valid, total - errors),
        "evidence_count": evidence_count,
        "evidence_invalid_cases": evidence_invalid_cases,
        "date_consistent": _ratio(total - errors - date_mismatch_cases, total - errors),
        "date_mentions": sum(len(_answer_dates(item.answer)) for item in selected if not item.error),
        "date_inconsistent_cases": date_mismatch_cases,
        "critical_must_cite": _ratio(critical_hits, critical_groups),
        "critical_must_cite_groups": critical_groups,
        "noncritical_must_cite": _ratio(noncritical_hits, noncritical_groups),
        "noncritical_must_cite_groups": noncritical_groups,
        "must_cite_misses": sorted(set(must_cite_misses)),
        "must_not_claim_violations": must_not_claim_violations,
        "must_not_claim_case_ids": must_not_claim_cases,
        "cross_session_violations": cross_session_violations,
        "cross_session_case_ids": cross_session_cases,
        "refusal_cases": refusal_cases,
        "refusal_correct": _ratio(refusal_correct, refusal_cases),
        "unexpected_refusals": unexpected_refusals,
        "refusal_with_evidence": refusal_with_evidence,
        "range_violations": range_violations,
        "range_violation_cases": range_violation_cases,
        "range_match": _ratio(total - errors - range_mismatch_cases, total - errors),
        "range_mismatch_cases": range_mismatch_cases,
        "web_cases": web_cases,
        "web_required_met": _ratio(web_required_met, web_cases),
        "web_missing_cases": max(web_cases - web_required_met, 0),
        "web_queries": web_queries,
        "web_leak_violations": web_leak_violations,
        "web_source_count": web_source_count,
        "web_source_valid": _ratio(web_sources_valid, web_source_count),
        "latency_p50_ms": round(_percentile(latencies, 50), 1),
        "latency_p95_ms": round(_percentile(latencies, 95), 1),
        "latency_max_ms": round(max(latencies), 1) if latencies else 0.0,
        "cost_median_usd": round(statistics.median(costs), 6) if costs else 0.0,
        "cost_total_usd": round(sum(costs), 6),
    }


def score_cards(
    cards: list[CardResult], split: str | list[str] | tuple[str, ...] | None = None
) -> dict[str, Any]:
    selected = _filter(cards, split)
    total = len(selected)
    errors = sum(1 for item in selected if item.error)
    valid = sum(1 for item in selected if item.error is None and item.evidence_valid)
    sync_ok = sum(1 for item in selected if item.error is None and item.sync_ok)
    return {
        "split": _split_label(split),
        "cards": total,
        "errors": errors,
        "card_evidence_valid": _ratio(valid, total - errors),
        "card_evidence_invalid": (total - errors) - valid,
        "card_duplicates": sum(1 for item in selected if item.duplicate_generated),
        "card_sync": _ratio(sync_ok, total - errors),
        "card_sync_failures": (total - errors) - sync_ok,
        "card_deleted_entry_citations": sum(1 for item in selected if item.deleted_entry_cited),
        "card_range_mismatches": sum(
            1 for item in selected if item.error is None and not item.range_contains_expected
        ),
        "card_scenarios": sorted({item.scenario for item in selected if item.scenario}),
        "card_latency_p50_ms": round(
            _percentile([float(item.latency_ms or 0.0) for item in selected], 50), 1
        ),
        "card_cost_total_usd": round(sum(float(item.cost_usd or 0.0) for item in selected), 6),
    }


def score_all(
    results: list[CaseResult],
    cards: list[CardResult] | None = None,
    split: str | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    return {
        "chat": score(results, split),
        "cards": score_cards(cards, split) if cards is not None else None,
    }


def failure_reasons(results: list[CaseResult]) -> dict[str, list[str]]:
    """Per-case failure labels for the aggregate report (never answer text)."""
    report: dict[str, list[str]] = {}
    for item in results:
        reasons: list[str] = []
        if item.error:
            reasons.append("error")
        else:
            if not _case_evidence_valid(item):
                reasons.append("evidence")
            if _case_has_date_mismatch(item):
                reasons.append("date")
            cited = _cited_ids(item)
            if any(not _group_hit(group, cited) for group in item.must_cite):
                reasons.append("must_cite")
            if _forbidden_hits(item):
                reasons.append("must_not_claim")
            expected_types = item.expected_types or (
                [item.expected_type] if item.expected_type else []
            )
            if "refusal" in expected_types and "clarify" not in expected_types:
                expected_types = [*expected_types, "clarify"]
            if "refusal" in expected_types and item.answer_type not in expected_types:
                reasons.append("refusal")
            elif "refusal" not in expected_types and item.answer_type == "refusal":
                reasons.append("unexpected_refusal")
            if _case_has_range_violation(item):
                reasons.append("range")
            if not _expected_range_match(item):
                reasons.append("range_mismatch")
            if _web_leak_count(item):
                reasons.append("web_leak")
            if item.web_required and not (item.web_sources or item.search_queries):
                reasons.append("web_missing")
        if reasons:
            report[item.case_id] = reasons
    return report
