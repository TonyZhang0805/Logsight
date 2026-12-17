"""Budgeted diary context (design §6.7, strategy C).

Full mode is used while every entry in the resolved ranges fits the token
budget. Once it does not, compact mode keeps a month-by-month digest plus the
full text of the most question-relevant entries. Only entries whose full text
is in the context become ``seen_ids``: a digest line is a pointer, not evidence
until a tool fetches the entry.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.chat.retrieval import entries_in_ranges, search_entries
from app.chat.schemas import TimeRange
from app.models import Entry
from app.services.diary import get_coverage

HISTORY_MAX_MESSAGES = 20
HISTORY_MAX_TOKENS = 8000
COMPACT_ENTRIES_PER_MONTH = 6
COMPACT_FULL_ENTRIES = 8
DIGEST_PREVIEW_CHARS = 80
DIGEST_HEADER = "【按月抽样摘要（摘要不是证据，引用只能用下面完整展示的日记）】"
FULL_HEADER = "【问题相关的完整日记（可以逐字引用）】"
CARD_HEADER = "【当前回忆卡（只是提示，不是日记证据）】"
HISTORY_HEADER = "【会话历史（只是对话，不是日记证据）】"

_TERM_SPLIT = re.compile(r"[^\w]+")
_STOP_TERMS = {
    "什么",
    "怎么",
    "怎样",
    "如何",
    "为什么",
    "哪些",
    "哪个",
    "多少",
    "是不是",
    "有没有",
    "我们",
    "你们",
    "他们",
    "自己",
    "这个",
    "那个",
    "一个",
    "最近",
    "现在",
    "可以",
    "但是",
    "因为",
    "所以",
    "然后",
    "已经",
    "没有",
    "不是",
    "还是",
    "就是",
    "那天",
    "这天",
    "时候",
    "我在",
}

_ROLE_LABELS = {"user": "用户", "assistant": "助手"}


@dataclass
class BuiltContext:
    text: str
    entries: list[Entry]
    seen_ids: set[str]
    mode: Literal["full", "compact"]
    token_estimate: int


def count_tokens(text: str) -> int:
    """Rough token estimate: Chinese ≈ chars / 1.6, per design §6.7.1."""
    if not text:
        return 0
    return math.ceil(len(text) / 1.6)


def _entry_block(entry: Entry) -> str:
    return f"[{entry.id}] {entry.entry_date.isoformat()}\n{entry.content}"


def _field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _preview(content: str) -> str:
    flattened = re.sub(r"\s+", " ", content or "").strip()
    if len(flattened) <= DIGEST_PREVIEW_CHARS:
        return flattened
    return f"{flattened[:DIGEST_PREVIEW_CHARS]}…"


def _history_pairs(history: Sequence[Any] | None) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for item in history or []:
        if isinstance(item, dict):
            role = str(item.get("role") or "")
            content = str(item.get("content") or "")
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            role = str(item[0])
            content = str(item[1])
        else:
            role = str(getattr(item, "role", "") or "")
            content = str(getattr(item, "content", "") or "")
        if content.strip():
            pairs.append((role, content))
    return pairs[-HISTORY_MAX_MESSAGES:]


def _history_block(
    history: Sequence[Any] | None, max_tokens: int = HISTORY_MAX_TOKENS
) -> str:
    selected: list[tuple[str, str]] = []
    used = count_tokens(HISTORY_HEADER)
    for role, content in reversed(_history_pairs(history)):
        line = f"{_ROLE_LABELS.get(role, role or '用户')}：{content}"
        cost = count_tokens(line)
        if used + cost > max_tokens:
            break
        selected.append((role, content))
        used += cost
    if not selected:
        return ""
    selected.reverse()
    lines = [HISTORY_HEADER]
    lines.extend(f"{_ROLE_LABELS.get(role, role or '用户')}：{content}" for role, content in selected)
    return "\n".join(lines)


def _card_block(card: Any | None) -> str:
    if card is None:
        return ""
    observation = str(_field(card, "observation", "") or "").strip()
    if not observation:
        return ""
    lines = [CARD_HEADER, observation]
    suggestions = [str(item) for item in (_field(card, "suggestions_json", []) or []) if str(item).strip()]
    if suggestions:
        lines.append("建议：" + "；".join(suggestions))
    evidence_ids = []
    for item in _field(card, "evidence_json", []) or []:
        entry_id = item.get("entry_id") if isinstance(item, dict) else None
        if entry_id:
            evidence_ids.append(str(entry_id))
    if evidence_ids:
        lines.append("卡片提到的日记：" + "、".join(evidence_ids))
    return "\n".join(lines)


def _full_diary_block(ranges: Sequence[TimeRange], entries: Sequence[Entry]) -> str:
    if not ranges:
        return ""
    lines = ["【日记原文（可以逐字引用）】"]
    if not entries:
        lines.append("这些时间范围里没有找到日记。")
        return "\n".join(lines)
    rendered: set[str] = set()
    for index, span in enumerate(ranges, start=1):
        chunk = [
            entry
            for entry in entries
            if span.start <= entry.entry_date <= span.end and entry.id not in rendered
        ]
        if not chunk:
            continue
        label = f"（{span.label}）" if span.label else ""
        lines.append(f"【范围 {index}：{span.start.isoformat()} – {span.end.isoformat()}{label}】")
        for entry in chunk:
            lines.append(_entry_block(entry))
            rendered.add(entry.id)
    return "\n".join(lines)


def _month_keys(start: date, end: date) -> list[str]:
    keys: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        keys.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return keys


def _question_terms(question: str, max_terms: int = 12) -> list[str]:
    """Cheap keyword candidates: ASCII words plus 2/3-char CJK n-grams.

    FTS5 has no Chinese segmenter and LIKE needs a literal needle, so the raw
    question is almost never a useful needle. N-grams give the digest access to
    the same "search by question keywords" behaviour design §6.7.3 asks for.
    """
    terms: list[str] = []
    for segment in _TERM_SPLIT.split(question or ""):
        if not segment:
            continue
        if segment.isascii():
            if len(segment) >= 2:
                terms.append(segment.lower())
            continue
        for size in (2, 3):
            for index in range(len(segment) - size + 1):
                term = segment[index : index + size]
                if term in _STOP_TERMS:
                    continue
                terms.append(term)
    return list(dict.fromkeys(terms))[:max_terms]


def _compact_hits(
    db: Session, question: str, ranges: Sequence[TimeRange]
) -> list[Entry]:
    if not ranges:
        return []
    hits: dict[str, Entry] = {}
    for term in _question_terms(question):
        for entry in search_entries(db, term, ranges, limit=COMPACT_FULL_ENTRIES):
            hits.setdefault(entry.id, entry)
        if len(hits) >= COMPACT_FULL_ENTRIES:
            break
    return list(hits.values())[:COMPACT_FULL_ENTRIES]


def _representatives(
    month_entries: Sequence[Entry], hit_order: dict[str, int]
) -> list[Entry]:
    """FTS hits first, then a couple of recent entries, then evenly spaced ones."""
    ordered = sorted(month_entries, key=lambda entry: entry.entry_date)
    selected: list[Entry] = []
    selected_ids: set[str] = set()

    hit_sorted = sorted(
        (entry for entry in month_entries if entry.id in hit_order),
        key=lambda entry: hit_order[entry.id],
    )
    for entry in hit_sorted:
        if len(selected) >= COMPACT_ENTRIES_PER_MONTH:
            break
        selected.append(entry)
        selected_ids.add(entry.id)

    added_recent = 0
    for entry in sorted(month_entries, key=lambda item: item.entry_date, reverse=True):
        if len(selected) >= COMPACT_ENTRIES_PER_MONTH or added_recent >= 2:
            break
        if entry.id in selected_ids:
            continue
        selected.append(entry)
        selected_ids.add(entry.id)
        added_recent += 1

    remaining = [entry for entry in ordered if entry.id not in selected_ids]
    need = COMPACT_ENTRIES_PER_MONTH - len(selected)
    if remaining and need > 0:
        if len(remaining) <= need:
            picks = remaining
        else:
            step = len(remaining) / need
            picks = [remaining[min(int(index * step), len(remaining) - 1)] for index in range(need)]
        picked_ids: set[str] = set()
        for entry in picks:
            if entry.id in picked_ids:
                continue
            picked_ids.add(entry.id)
            selected.append(entry)

    return sorted(selected, key=lambda entry: entry.entry_date)


def _digest_block(
    ranges: Sequence[TimeRange],
    entries: Sequence[Entry],
    hits: Sequence[Entry],
) -> str:
    if not ranges or not entries:
        return ""
    month_keys = sorted({key for span in ranges for key in _month_keys(span.start, span.end)})
    by_month: dict[str, list[Entry]] = {key: [] for key in month_keys}
    for entry in entries:
        key = entry.entry_date.strftime("%Y-%m")
        if key in by_month:
            by_month[key].append(entry)
    if not any(by_month.values()):
        return ""

    hit_order = {entry.id: index for index, entry in enumerate(hits)}
    lines = [DIGEST_HEADER]
    for key in month_keys:
        month_entries = by_month[key]
        if not month_entries:
            lines.append(f"{key}：共 0 篇")
            continue
        first, last = month_entries[0].entry_date, month_entries[-1].entry_date
        lines.append(f"{key}：共 {len(month_entries)} 篇（{first.isoformat()} – {last.isoformat()}）")
        for entry in _representatives(month_entries, hit_order):
            lines.append(f"- [{entry.id}] {entry.entry_date.isoformat()} {_preview(entry.content)}")
    return "\n".join(lines)


def _compact_context(
    db: Session,
    ranges: Sequence[TimeRange],
    question: str,
    history: Sequence[Any] | None,
    card: Any | None,
    budget_tokens: int,
    coverage_block: str,
    entries: Sequence[Entry],
) -> BuiltContext:
    hits = _compact_hits(db, question, ranges)
    digest_block = _digest_block(ranges, entries, hits)
    core = [section for section in (coverage_block, digest_block) if section]
    # The month index is the irreducible compact payload; the budget trims full
    # entries and history first, so a tiny budget still yields a usable index.
    cap = max(budget_tokens, count_tokens("\n\n".join(core)))

    parts = list(core)
    seen_ids: set[str] = set()
    full_entries: list[Entry] = []

    if hits:
        blocks: list[str] = []
        for entry in hits:
            trial = "\n".join([FULL_HEADER, *blocks, _entry_block(entry)])
            if count_tokens("\n\n".join([*parts, trial])) > cap:
                continue
            blocks.append(_entry_block(entry))
            seen_ids.add(entry.id)
            full_entries.append(entry)
        if blocks:
            parts.append("\n".join([FULL_HEADER, *blocks]))

    card_text = _card_block(card)
    if card_text and count_tokens("\n\n".join([*parts, card_text])) <= cap:
        parts.append(card_text)

    remaining = cap - count_tokens("\n\n".join(parts))
    if remaining > 8:
        history_text = _history_block(history, max_tokens=min(HISTORY_MAX_TOKENS, remaining))
        if history_text and count_tokens("\n\n".join([*parts, history_text])) <= cap:
            parts.append(history_text)

    text = "\n\n".join(parts)
    return BuiltContext(
        text=text,
        entries=full_entries,
        seen_ids=seen_ids,
        mode="compact",
        token_estimate=count_tokens(text),
    )


def build_context(
    db: Session,
    ranges: Sequence[TimeRange],
    question: str,
    history: Sequence[Any] | None,
    card: Any | None,
    budget_tokens: int = 48000,
) -> BuiltContext:
    """Build the diary context, switching to compact mode when full text exceeds the budget."""
    range_list = list(ranges or [])
    coverage = get_coverage(db)
    coverage_block = f"【日记覆盖】\n{coverage.prompt_text()}"
    entries = entries_in_ranges(db, range_list)
    diary_block = _full_diary_block(range_list, entries)
    card_block = _card_block(card)
    history_block = _history_block(history)
    text = "\n\n".join(
        section for section in (coverage_block, diary_block, card_block, history_block) if section
    )
    estimate = count_tokens(text)
    if estimate <= budget_tokens:
        return BuiltContext(
            text=text,
            entries=entries,
            seen_ids={entry.id for entry in entries},
            mode="full",
            token_estimate=estimate,
        )
    return _compact_context(
        db,
        range_list,
        question,
        history,
        card,
        budget_tokens,
        coverage_block,
        entries,
    )
