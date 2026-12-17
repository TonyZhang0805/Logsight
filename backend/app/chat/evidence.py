"""Deterministic evidence gate for chat answers (design §6.8).

The model may only cite what it has actually seen: the entry must exist, be part
of the context (``seen_ids``), fall inside the resolved time ranges, and the
quote must be an exact substring of the diary text. There is no fuzzy repair:
a failed answer gets one repair round with the precise reason, then a warm
refusal fallback.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app.chat.schemas import (
    ChatAnswer,
    ChatAnswerDraft,
    ChatEvidence,
    ChatEvidenceDraft,
    TimeRange,
)
from app.models import Entry

MAX_EVIDENCE = 6
MIN_QUOTE_CHARS = 6
MIN_MEANINGFUL_CHARS = 4
MIN_QUOTE_WARNING = "没有找到足够的细节，不想替你编"
HKT = ZoneInfo("Asia/Hong_Kong")

_WHITESPACE = re.compile(r"\s+")
_DATE_TOKEN = re.compile(
    r"(?:(\d{4})[年-])?(\d{1,2})月(\d{1,2})[日号]|(\d{4})-(\d{2})-(\d{2})"
)
_CN_DATE = re.compile(r"([一二三四五六七八九十]{1,3})月([一二三四五六七八九十]{1,3})[日号]")
_CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

_REPAIR_DETAILS = {
    "no_evidence": "答案类型是 recall，但没有给出任何证据",
    "too_many_evidence": f"证据超过 {MAX_EVIDENCE} 条",
    "missing_entry_id": "证据缺少 entry_id",
    "entry_not_found": "entry_id 在日记库里不存在",
    "entry_not_seen": "entry_id 不在这次看过的上下文里",
    "entry_out_of_range": "entry_id 不在这次的时间范围里",
    "quote_too_short": f"quote 少于 {MIN_QUOTE_CHARS} 个字符",
    "quote_not_meaningful": "quote 只有标点或没有实际内容",
    "quote_not_found": "quote 不是日记原文的逐字片段",
    "range_outside_context": "used_ranges 超出了这次实际读取的时间范围",
    "unsupported_date": "正文提到了具体日期，但没有对应证据，也不是问题里的日期",
}


class EvidenceError(ValueError):
    def __init__(self, reason: str, detail: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def _normalize(text: str) -> str:
    return _WHITESPACE.sub(" ", text or "").strip()


def _meaningful_chars(text: str) -> int:
    return sum(1 for char in text if char.isalnum())


def _in_ranges(entry_date, ranges: Sequence[TimeRange]) -> bool:
    return any(span.start <= entry_date <= span.end for span in ranges)


def _copy_ranges(ranges: Sequence[TimeRange]) -> list[TimeRange]:
    return [TimeRange(span.start, span.end, span.label, span.role) for span in ranges]


def _range_contains(outer: TimeRange, inner: TimeRange) -> bool:
    return outer.start <= inner.start and inner.end <= outer.end


def _cn_number(text: str) -> int:
    if not text:
        return 0
    if text == "十":
        return 10
    if text.startswith("十"):
        return 10 + _CN_DIGITS.get(text[1:], 0)
    if text.endswith("十"):
        return _CN_DIGITS.get(text[:-1], 0) * 10
    if "十" in text:
        left, right = text.split("十", 1)
        return _CN_DIGITS.get(left, 0) * 10 + _CN_DIGITS.get(right, 0)
    return _CN_DIGITS.get(text, 0)


def _date_mentions(text: str) -> set[tuple[int | None, int, int]]:
    mentions: set[tuple[int | None, int, int]] = set()
    for match in _DATE_TOKEN.finditer(text or ""):
        if match.group(4):
            mentions.add((int(match.group(4)), int(match.group(5)), int(match.group(6))))
            continue
        month, day = int(match.group(2)), int(match.group(3))
        year = int(match.group(1)) if match.group(1) else None
        mentions.add((year, month, day))
    for match in _CN_DATE.finditer(text or ""):
        mentions.add((None, _cn_number(match.group(1)), _cn_number(match.group(2))))
    return mentions


def _date_supported(
    mention: tuple[int | None, int, int], supported: set[tuple[int, int, int]]
) -> bool:
    year, month, day = mention
    if month > 12 or day > 31:
        return True
    if year is not None:
        return (year, month, day) in supported
    return any(month == item[1] and day == item[2] for item in supported)


def _inferred_year(now: datetime, month: int, day: int) -> int | None:
    moment = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    today = moment.astimezone(HKT).date()
    try:
        candidate = date(today.year, month, day)
    except ValueError:
        return None
    return today.year - 1 if candidate > today else today.year


def _format_date_mention(mention: tuple[int | None, int, int]) -> str:
    year, month, day = mention
    return f"{year}年{month}月{day}日" if year is not None else f"{month}月{day}日"


def _unsupported_date_labels(
    answer: str, evidence: Sequence[ChatEvidence], question: str, now: datetime
) -> list[str]:
    evidence_dates = {
        (item.entry_date.year, item.entry_date.month, item.entry_date.day) for item in evidence
    }
    supported: set[tuple[int, int, int]] = set(evidence_dates)
    for year, month, day in _date_mentions(question):
        if year is not None:
            supported.add((year, month, day))
            continue
        if not 1 <= month <= 12 or not 1 <= day <= 31:
            continue
        # A yearless question date may be spelled with a year in the answer.
        # Allow the year(s) of matching evidence, or (when there is no such
        # evidence) the single year the date parser infers from today.
        years = {item[0] for item in evidence_dates if (item[1], item[2]) == (month, day)}
        if not years:
            inferred = _inferred_year(now, month, day)
            if inferred is not None:
                years.add(inferred)
        supported.update((year, month, day) for year in years)
    unsupported: list[str] = []
    for mention in sorted(_date_mentions(answer), key=lambda item: (item[1], item[2], item[0] or 0)):
        if _date_supported(mention, supported):
            continue
        label = _format_date_mention(mention)
        if label not in unsupported:
            unsupported.append(label)
    return unsupported


def _scope_text(ranges: Sequence[TimeRange]) -> str:
    labels: list[str] = []
    for span in ranges:
        if span.label == "全部日记":
            labels.append("全部")
        elif span.label:
            labels.append(span.label)
        else:
            labels.append(f"{span.start.isoformat()} 至 {span.end.isoformat()}")
    return "、".join(labels)


def _validate_evidence(
    item: ChatEvidenceDraft,
    entries_by_id: Mapping[str, Entry],
    seen_ids: set[str],
    ranges: Sequence[TimeRange],
) -> ChatEvidence:
    entry_id = (item.entry_id or "").strip()
    if not entry_id:
        raise EvidenceError("missing_entry_id")

    entry = entries_by_id.get(entry_id)
    if entry is None:
        raise EvidenceError("entry_not_found", detail=entry_id)
    if entry_id not in seen_ids:
        raise EvidenceError("entry_not_seen", detail=entry_id)
    if not _in_ranges(entry.entry_date, ranges):
        raise EvidenceError("entry_out_of_range", detail=entry_id)

    quote = _normalize(item.quote or "")
    if len(quote) < MIN_QUOTE_CHARS:
        raise EvidenceError("quote_too_short")
    if _meaningful_chars(quote) < MIN_MEANINGFUL_CHARS:
        raise EvidenceError("quote_not_meaningful")
    if quote not in _normalize(entry.content):
        raise EvidenceError("quote_not_found")

    return ChatEvidence(
        entry_id=entry_id,
        quote=(item.quote or "").strip(),
        note=item.note,
        entry_date=entry.entry_date,
        entry_updated_at=entry.updated_at,
        content_hash=entry.content_hash,
    )


def validate_answer(
    draft: ChatAnswerDraft,
    entries_by_id: Mapping[str, Entry],
    seen_ids: set[str],
    ranges: Sequence[TimeRange],
    now: datetime,
    question: str = "",
) -> ChatAnswer:
    """Validate a model answer and snapshot the cited entries.

    ``now`` is the server's current time; it is only used to infer the single
    year of a yearless date mentioned in the question when no evidence carries
    that month/day.
    """
    if not isinstance(draft, ChatAnswerDraft):
        draft = ChatAnswerDraft.model_validate(draft)
    if not isinstance(seen_ids, set):
        seen_ids = set(seen_ids)

    evidence_drafts = list(draft.evidence or [])
    if len(evidence_drafts) > MAX_EVIDENCE:
        raise EvidenceError("too_many_evidence", detail=str(len(evidence_drafts)))
    if draft.answer_type == "recall" and not evidence_drafts:
        raise EvidenceError("no_evidence")

    used_ranges = list(draft.used_ranges) if draft.used_ranges else _copy_ranges(ranges)
    if not ranges:
        used_ranges = []
    else:
        for used in used_ranges:
            if not any(_range_contains(allowed, used) for allowed in ranges):
                raise EvidenceError("range_outside_context")
    evidence = [
        _validate_evidence(item, entries_by_id, seen_ids, ranges) for item in evidence_drafts
    ]
    unsupported_dates = _unsupported_date_labels(draft.answer or "", evidence, question, now)
    if unsupported_dates:
        raise EvidenceError("unsupported_date", detail="、".join(unsupported_dates))
    return ChatAnswer(
        answer_type=draft.answer_type,
        answer=(draft.answer or "").strip(),
        evidence=evidence,
        used_ranges=used_ranges,
        limitations=draft.limitations,
    )


def fallback_answer(ranges: Sequence[TimeRange]) -> ChatAnswer:
    """Warm refusal text (design §6.8.3); never guesses and never cites."""
    scope = _scope_text(ranges)
    if scope:
        answer = (
            f"我在你{scope}的日记里{MIN_QUOTE_WARNING}。"
            "要不要换一个时间范围，或者提醒我一个关键词？"
        )
    else:
        answer = (
            f"我在你的日记里{MIN_QUOTE_WARNING}。"
            "要不要换一个时间范围，或者提醒我一个关键词？"
        )
    return ChatAnswer(
        answer_type="refusal",
        answer=answer,
        evidence=[],
        used_ranges=_copy_ranges(ranges),
    )


def repair_message(reason: str, detail: str | None = None) -> str:
    """Name the exact gate failure and ask for a corrected answer JSON."""
    message = _REPAIR_DETAILS.get(reason, f"证据校验没有通过（{reason}）")
    context = ""
    if detail:
        if reason == "unsupported_date":
            context = f"具体涉及：{detail}；请删掉这些日期，或为它们补上对应的逐字证据。"
        elif reason in {"entry_not_found", "entry_not_seen", "entry_out_of_range"}:
            context = f"具体涉及 entry_id：{detail}。"
        elif reason == "too_many_evidence":
            context = f"当前有 {detail} 条。"
        else:
            context = f"细节：{detail}。"
    return (
        f"证据校验失败：{message}。"
        f"{context}"
        "请只引用上下文中出现过的 [entry_id]，quote 必须逐字复制日记原文"
        f"（至少 {MIN_QUOTE_CHARS} 个字符，不能改写、不能编造），并且落在本次时间范围内。"
        "请重新输出完整的 JSON 答案。"
    )
