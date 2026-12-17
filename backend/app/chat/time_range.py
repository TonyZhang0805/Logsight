from __future__ import annotations

import asyncio
import calendar
import re
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from app.chat.schemas import ResolvedTime, TimeRange
from app.services.diary import DiaryCoverage

if TYPE_CHECKING:
    from app.engine import ChatEngine

HK = ZoneInfo("Asia/Hong_Kong")
TIME_PARSE_TIMEOUT = 15.0
MAX_RANGES = 3
ROLE_ORDER = ("primary", "comparison", "context")

_CN_NUMBERS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
    "十一": 11,
    "十二": 12,
}
_CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

_ANCHOR_WORDS = ("刚来", "开学", "实习", "答辩", "分手", "搬", "第一次")
_PAST_EVENT_WORDS = ("医院", "医生", "检查", "膝盖", "手术", "生病", "面试", "搬家", "电话", "那天", "那次", "当时")
_FOLLOW_UP_WORDS = ("后来", "之后", "然后", "接着")
_META_WORDS = ("你能做什么", "你是谁", "怎么用", "能看什么", "隐私", "联网", "帮助")
_GROWTH_WORDS = ("变化", "成长", "进步", "更", "越来越", "有没有变", "模式", "比起", "相比")
_ACHIEVEMENT_WORDS = ("做成", "成就", "成功", "完成", "搞定", "拿到", "收获", "赢")
_FAILURE_WORDS = ("失败", "搞砸", "后悔", "没做好", "错过", "被拒", "拒绝")
_FACT_WORDS = ("那次", "哪次", "哪天", "什么时候", "哪一天", "那天", "当时", "说了什么")
_MOOD_WORDS = (
    "心情",
    "情绪",
    "感受",
    "状态",
    "开心",
    "难过",
    "焦虑",
    "累",
    "疲惫",
    "压力",
    "低落",
    "委屈",
    "放松",
    "怎么样",
    "这段时间",
    "最近",
)

_CONG_RANGE = re.compile(r"从([^，,。；;？?！!\n]{1,18}?)(?:到|至)([^，,。；;？?！!\n]{1,18})")
_ISO_DATE_RANGE = re.compile(
    r"(\d{4}-\d{2}-\d{2})\s*(?:到|至|~|—|－|-)\s*(\d{4}-\d{2}-\d{2})"
)
_ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_ISO_MONTH = re.compile(r"(?<!\d)(\d{4})-(\d{2})(?!-\d)")
_YEAR_MONTH_DAY = re.compile(r"(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})[日号]")
_YEAR_MONTH = re.compile(r"(?<!\d)(\d{4})年(\d{1,2})月")
_MONTH_DAY = re.compile(r"(?<!\d)(\d{1,2})月(\d{1,2})[日号]")
_MONTH_NUM = re.compile(r"(?<!\d)(\d{1,2})月")
_MONTH_CN = re.compile(r"([一二三四五六七八九十]{1,2})月")
_LAST_MONTH = re.compile(r"上个月|上月")
_THIS_WEEK = re.compile(r"这周|本周|这个星期")
_LAST_WEEK = re.compile(r"上周|上个星期")
_TODAY = re.compile(r"今天|今日")
_YESTERDAY = re.compile(r"昨天|昨日")
_RECENT_DAYS = re.compile(r"最近\s*(\d+|[一二三四五六七八九十]{1,2})\s*天")
_PAST_MONTHS = re.compile(r"过去\s*(\d+|[一二三四五六七八九十]{1,2})\s*个月")
_LAST_YEAR = re.compile(r"去年")
_THIS_YEAR = re.compile(r"今年")
_MONTH_TOKEN = (
    r"(?:\d{1,2}|[一二三四五六七八九十]{1,2})\s*月"
    r"(?:\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[日号])?"
)
_MONTH_TOKEN_RE = re.compile(_MONTH_TOKEN)
_MONTH_TOKEN_PARTS = re.compile(
    r"^(?P<month>\d{1,2}|[一二三四五六七八九十]{1,2})\s*月"
    r"(?:\s*(?P<day>\d{1,2}|[一二三四五六七八九十]{1,3})\s*[日号])?$"
)
_RELATIVE_YEAR_CHAIN = re.compile(
    rf"(?:去年|今年)(?:的)?\s*{_MONTH_TOKEN}"
    rf"(?:\s*(?:和|与|及|、)\s*{_MONTH_TOKEN})*"
)
_EXPLICIT_YEAR_CHAIN = re.compile(
    rf"(?<!\d)(\d{{4}})年{_MONTH_TOKEN}"
    rf"(?:\s*(?:和|与|及|、)\s*{_MONTH_TOKEN})*"
)
_YEAR_SAME_MONTH_DAY_RANGE = re.compile(
    r"(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})[日号]?\s*(?:到|至|~|—|－|-)\s*(\d{1,2})[日号]?(?!\d)"
)

_POINT = (
    r"(?:\d{4}-\d{2}-\d{2}"
    r"|\d{4}-\d{2}"
    r"|\d{4}年\d{1,2}月(?:\d{1,2}[日号])?"
    r"|\d{1,2}月(?:\d{1,2}[日号])?"
    r"|[一二三四五六七八九十]{1,2}月(?:\d{1,2}[日号])?)"
)
_RANGE_NO_CONG = re.compile(rf"({_POINT})\s*(?:到|至|~|—|－)\s*({_POINT})")
# "10月16日到19日": the right side omits the month.
_SAME_MONTH_DAY_RANGE = re.compile(
    r"(?<!\d)(\d{1,2})月(\d{1,2})[日号]?\s*(?:到|至|~|—|－|-)\s*(\d{1,2})[日号]?(?!\d)"
)


def _hk_date(now: datetime) -> date:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(HK).date()


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _add_months(day: date, months: int) -> date:
    total = day.year * 12 + (day.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _parse_count(value: str) -> int | None:
    if value.isdigit():
        return int(value)
    return _CN_NUMBERS.get(value)


def _month_range(year: int, month: int, label: str | None = None) -> TimeRange | None:
    if not 1 <= month <= 12:
        return None
    start, end = _month_bounds(year, month)
    return TimeRange(start, end, label or f"{year}年{month}月")


def _guess_month_year(today: date, month: int) -> int:
    return today.year - (1 if month > today.month else 0)


def _day_range(today: date, month: int, day: int) -> TimeRange | None:
    if not 1 <= month <= 12:
        return None
    year = today.year
    try:
        candidate = date(year, month, day)
    except ValueError:
        return None
    if candidate > today:
        try:
            candidate = date(year - 1, month, day)
        except ValueError:
            return None
    return TimeRange(candidate, candidate, f"{candidate.year}年{month}月{day}日")


def _point(text: str, today: date) -> TimeRange | None:
    if _TODAY.search(text):
        return TimeRange(today, today, "今天")
    if _YESTERDAY.search(text):
        day = today - timedelta(days=1)
        return TimeRange(day, day, "昨天")
    if _LAST_MONTH.search(text):
        return _last_month_range(today)
    match = _ISO_DATE.search(text)
    if match:
        try:
            day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
        return TimeRange(day, day, day.isoformat())
    match = _ISO_MONTH.search(text)
    if match:
        return _month_range(int(match.group(1)), int(match.group(2)))
    match = _YEAR_MONTH_DAY.search(text)
    if match:
        try:
            day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
        return TimeRange(day, day, day.isoformat())
    match = _YEAR_MONTH.search(text)
    if match:
        return _month_range(int(match.group(1)), int(match.group(2)))
    match = _MONTH_DAY.search(text)
    if match:
        return _day_range(today, int(match.group(1)), int(match.group(2)))
    match = _MONTH_NUM.search(text)
    if match:
        month = int(match.group(1))
        return _month_range(_guess_month_year(today, month), month)
    match = _MONTH_CN.search(text)
    if match:
        month = _CN_NUMBERS.get(match.group(1))
        if month is None:
            return None
        return _month_range(_guess_month_year(today, month), month)
    return None


def _explicit_year(text: str) -> int | None:
    match = (
        _ISO_DATE.search(text)
        or _ISO_MONTH.search(text)
        or _YEAR_MONTH_DAY.search(text)
        or _YEAR_MONTH.search(text)
    )
    if match is None:
        return None
    return int(match.group(1))


def _point_in_year(text: str, year: int) -> TimeRange | None:
    # Dec 31 makes `_day_range` / `_guess_month_year` keep the requested year.
    return _point(text, date(year, 12, 31))


def _clamp_range(rng: TimeRange, coverage: DiaryCoverage) -> TimeRange | None:
    first, last = coverage.first_date, coverage.last_date
    if first is None and last is None:
        return None
    start = rng.start if first is None else max(rng.start, first)
    end = rng.end if last is None else min(rng.end, last)
    if start > end:
        return None
    return TimeRange(start, end, rng.label, rng.role)


def _week_range(today: date, offset_days: int, label: str) -> TimeRange:
    start = today - timedelta(days=today.weekday()) - timedelta(days=offset_days)
    return TimeRange(start, start + timedelta(days=6), label)


def _last_month_range(today: date) -> TimeRange | None:
    anchor = _add_months(date(today.year, today.month, 1), -1)
    return _month_range(anchor.year, anchor.month, "上个月")


def _recent_days_range(match: re.Match[str], today: date) -> TimeRange | None:
    count = _parse_count(match.group(1))
    if count is None or not 1 <= count <= 3660:
        return None
    return TimeRange(today - timedelta(days=count - 1), today, f"最近{count}天")


def _past_months_range(match: re.Match[str], today: date) -> TimeRange | None:
    count = _parse_count(match.group(1))
    if count is None or not 1 <= count <= 120:
        return None
    start = _add_months(date(today.year, today.month, 1), -(count - 1))
    return TimeRange(start, today, f"过去{count}个月")


def _cn_day(value: str) -> int | None:
    if value.isdigit():
        return int(value)
    if value == "十":
        return 10
    if value.startswith("十"):
        rest = value[1:]
        return 10 + _CN_DIGITS[rest] if rest in _CN_DIGITS else None
    if value.endswith("十"):
        head = value[:-1]
        return _CN_DIGITS[head] * 10 if head in _CN_DIGITS else None
    if "十" in value:
        left, right = value.split("十", 1)
        if left in _CN_DIGITS and right in _CN_DIGITS:
            return _CN_DIGITS[left] * 10 + _CN_DIGITS[right]
        return None
    return _CN_DIGITS.get(value)


def _format_month_token(token: str, year: int) -> str | None:
    match = _MONTH_TOKEN_PARTS.match(token.strip())
    if match is None:
        return None
    month_token = match.group("month")
    month = int(month_token) if month_token.isdigit() else _CN_NUMBERS.get(month_token)
    if month is None or not 1 <= month <= 12:
        return None
    day_token = match.group("day")
    if day_token is None:
        return f"{year}年{month}月"
    day = int(day_token) if day_token.isdigit() else _cn_day(day_token)
    if day is None or not 1 <= day <= 31:
        return None
    return f"{year}年{month}月{day}日"


def _format_year_chain(tail: str, year: int) -> str | None:
    parts: list[str] = []
    last = 0
    for token_match in _MONTH_TOKEN_RE.finditer(tail):
        formatted = _format_month_token(token_match.group(0), year)
        if formatted is None:
            return None
        parts.append(tail[last : token_match.start()])
        parts.append(formatted)
        last = token_match.end()
    parts.append(tail[last:])
    return "".join(parts)


def _expand_relative_year_months(text: str, today: date) -> str:
    """Resolve 去年/今年 on the month(s) that follow it before month parsing.

    Enumeration connectors share the relative year ("去年1月和3月"). Range
    endpoints are left yearless so the range builder can decide whether the
    right endpoint stays in the same year or rolls into the next.
    """

    def replace(match: re.Match[str]) -> str:
        whole = match.group(0)
        prefix = re.match(r"(?:去年|今年)(?:的)?\s*", whole)
        assert prefix is not None
        year = today.year - (1 if whole.startswith("去年") else 0)
        formatted = _format_year_chain(whole[prefix.end() :], year)
        return formatted if formatted is not None else whole

    return _RELATIVE_YEAR_CHAIN.sub(replace, text)


def _expand_explicit_year_months(text: str) -> str:
    """Share an explicit YYYY年 with enumerated months ("2025年1月和3月")."""

    def replace(match: re.Match[str]) -> str:
        whole = match.group(0)
        year = int(match.group(1))
        formatted = _format_year_chain(whole[len(match.group(1)) + 1 :], year)
        return formatted if formatted is not None else whole

    return _EXPLICIT_YEAR_CHAIN.sub(replace, text)


def _consume(
    masked: str,
    pattern: re.Pattern[str],
    builder,
    found: list[tuple[int, TimeRange]],
) -> str:
    cursor = 0
    while True:
        match = pattern.search(masked, cursor)
        if match is None:
            return masked
        rng = builder(match)
        if rng is None:
            # Do not swallow the text of a failed range: "从七月刷到分享，
            # 到十一月决定转方向" still contains two usable month points.
            cursor = match.start() + 1
            continue
        found.append((match.start(), rng))
        masked = masked[: match.start()] + " " * (match.end() - match.start()) + masked[match.end() :]


def parse_explicit_ranges(question: str, now: datetime) -> list[TimeRange] | None:
    """Parse explicit dates / relative time words; None when the question has no time cue."""
    text = question or ""
    if not text.strip():
        return None
    today = _hk_date(now)
    text = _expand_relative_year_months(text, today)
    text = _expand_explicit_year_months(text)
    found: list[tuple[int, TimeRange]] = []

    def combined(match: re.Match[str]) -> TimeRange | None:
        left_text = match.group(1)
        right_text = match.group(2)
        left = _point(left_text, today)
        if left is None:
            return None
        left_year = _explicit_year(left_text)
        right_year = _explicit_year(right_text)
        if left_year is not None and right_year is None:
            right = _point_in_year(right_text, left_year)
            if right is None:
                return None
            if right.end < left.start:
                right = _point_in_year(right_text, left_year + 1)
        else:
            right = _point(right_text, today)
            if right is None:
                return None
            if right.end < left.start and left_year is None:
                # "12月5号到1月2号": the right endpoint was inferred in the
                # current year, so move the left one to the previous year
                # instead of letting TimeRange swap them into a whole year.
                fallback_year = (
                    right.start.year - 1 if right_year is not None else left.start.year - 1
                )
                left = _point_in_year(left_text, fallback_year)
                if left is None:
                    return None
        if right is None or right.end < left.start:
            return None
        return TimeRange(left.start, right.end, f"{left.start.isoformat()} 至 {right.end.isoformat()}")

    def iso_combined(match: re.Match[str]) -> TimeRange | None:
        try:
            left = date.fromisoformat(match.group(1))
            right = date.fromisoformat(match.group(2))
        except ValueError:
            return None
        return TimeRange(left, right, f"{left.isoformat()} 至 {right.isoformat()}")

    def iso_date(match: re.Match[str]) -> TimeRange | None:
        try:
            day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
        return TimeRange(day, day, day.isoformat())

    def iso_month(match: re.Match[str]) -> TimeRange | None:
        return _month_range(int(match.group(1)), int(match.group(2)))

    def year_month_day(match: re.Match[str]) -> TimeRange | None:
        try:
            day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
        return TimeRange(day, day, day.isoformat())

    def year_month(match: re.Match[str]) -> TimeRange | None:
        return _month_range(int(match.group(1)), int(match.group(2)))

    def month_day(match: re.Match[str]) -> TimeRange | None:
        return _day_range(today, int(match.group(1)), int(match.group(2)))

    def month_num(match: re.Match[str]) -> TimeRange | None:
        month = int(match.group(1))
        return _month_range(_guess_month_year(today, month), month)

    def month_cn(match: re.Match[str]) -> TimeRange | None:
        month = _CN_NUMBERS.get(match.group(1))
        if month is None:
            return None
        return _month_range(_guess_month_year(today, month), month)

    masked = _consume(text, _CONG_RANGE, combined, found)
    masked = _consume(masked, _ISO_DATE_RANGE, iso_combined, found)
    masked = _consume(masked, _RANGE_NO_CONG, combined, found)

    def year_same_month_day(match: re.Match[str]) -> TimeRange | None:
        year, month = int(match.group(1)), int(match.group(2))
        try:
            start = date(year, month, int(match.group(3)))
            end = date(year, month, int(match.group(4)))
        except ValueError:
            return None
        if end < start:
            return None
        return TimeRange(start, end, f"{year}年{month}月{start.day}日至{end.day}日")

    def same_month_day(match: re.Match[str]) -> TimeRange | None:
        month = int(match.group(1))
        start_range = _day_range(today, month, int(match.group(2)))
        if start_range is None:
            return None
        try:
            end = date(start_range.start.year, month, int(match.group(3)))
        except ValueError:
            return None
        if end < start_range.start:
            return None
        return TimeRange(start_range.start, end, f"{month}月{start_range.start.day}日至{end.day}日")

    masked = _consume(masked, _YEAR_SAME_MONTH_DAY_RANGE, year_same_month_day, found)
    masked = _consume(masked, _SAME_MONTH_DAY_RANGE, same_month_day, found)
    masked = _consume(masked, _LAST_MONTH, lambda match: _last_month_range(today), found)
    masked = _consume(masked, _THIS_WEEK, lambda match: _week_range(today, 0, "这周"), found)
    masked = _consume(masked, _LAST_WEEK, lambda match: _week_range(today, 7, "上周"), found)
    masked = _consume(masked, _TODAY, lambda match: TimeRange(today, today, "今天"), found)
    masked = _consume(
        masked,
        _YESTERDAY,
        lambda match: TimeRange(today - timedelta(days=1), today - timedelta(days=1), "昨天"),
        found,
    )
    masked = _consume(masked, _RECENT_DAYS, lambda match: _recent_days_range(match, today), found)
    masked = _consume(masked, _PAST_MONTHS, lambda match: _past_months_range(match, today), found)
    masked = _consume(
        masked,
        _LAST_YEAR,
        lambda match: TimeRange(
            date(today.year - 1, 1, 1), date(today.year - 1, 12, 31), "去年"
        ),
        found,
    )
    masked = _consume(
        masked,
        _THIS_YEAR,
        lambda match: TimeRange(date(today.year, 1, 1), date(today.year, 12, 31), "今年"),
        found,
    )
    masked = _consume(masked, _YEAR_MONTH_DAY, year_month_day, found)
    masked = _consume(masked, _ISO_DATE, iso_date, found)
    masked = _consume(masked, _ISO_MONTH, iso_month, found)
    masked = _consume(masked, _YEAR_MONTH, year_month, found)
    masked = _consume(masked, _MONTH_DAY, month_day, found)
    masked = _consume(masked, _MONTH_NUM, month_num, found)
    masked = _consume(masked, _MONTH_CN, month_cn, found)

    ordered = [item for _, item in sorted(found, key=lambda pair: pair[0])]
    if not ordered:
        return None
    for index, item in enumerate(ordered):
        item.role = ROLE_ORDER[min(index, MAX_RANGES - 1)]
    return ordered[:MAX_RANGES]


def _question_type(question: str) -> str:
    text = question or ""
    if any(word in text for word in _ANCHOR_WORDS):
        return "anchor"
    if any(word in text for word in _META_WORDS):
        return "meta"
    if any(word in text for word in _GROWTH_WORDS):
        return "growth"
    if any(word in text for word in _ACHIEVEMENT_WORDS):
        return "achievement"
    if any(word in text for word in _FAILURE_WORDS):
        return "failure"
    if any(word in text for word in _FACT_WORDS):
        return "fact"
    if any(word in text for word in _MOOD_WORDS):
        return "mood"
    return "ambiguous"


def _estimate_count(coverage: DiaryCoverage, start: date, end: date) -> int:
    total = 0
    for month, count in coverage.month_counts.items():
        try:
            year_text, month_text = month.split("-")
            year, month = int(year_text), int(month_text)
        except ValueError:
            continue
        month_start, month_end = _month_bounds(year, month)
        if month_start <= end and month_end >= start:
            total += count
    return total


def _window_ranges(
    today: date,
    coverage: DiaryCoverage,
    days: int,
    comparison_days: int = 0,
    label: str = "",
    comparison_label: str = "",
) -> list[TimeRange]:
    first, last = coverage.first_date, coverage.last_date
    if first is None or last is None:
        return []

    def build(reference: date) -> list[TimeRange] | None:
        start = reference - timedelta(days=days - 1)
        primary = _clamp_range(TimeRange(start, reference, label), coverage)
        if primary is None:
            return None
        result = [primary]
        if comparison_days > 0:
            comparison_end = start - timedelta(days=1)
            comparison_start = comparison_end - timedelta(days=comparison_days - 1)
            comparison = _clamp_range(
                TimeRange(comparison_start, comparison_end, comparison_label, role="comparison"),
                coverage,
            )
            if comparison is not None:
                result.append(comparison)
        return result

    for reference in (today, last):
        ranges = build(reference)
        if ranges:
            return ranges
    return [TimeRange(first, last, "全部日记")]


def _mood_ranges(today: date, coverage: DiaryCoverage) -> tuple[list[TimeRange], int]:
    days = 14
    ranges = _window_ranges(
        today,
        coverage,
        days,
        comparison_days=days,
        label=f"近{days}天",
        comparison_label=f"前{days}天",
    )
    primary = next((item for item in ranges if item.role == "primary"), None)
    if primary is not None and _estimate_count(coverage, primary.start, primary.end) < 3:
        days = 30
        ranges = _window_ranges(
            today,
            coverage,
            days,
            comparison_days=days,
            label=f"近{days}天",
            comparison_label=f"前{days}天",
        )
    return ranges, days


def _growth_ranges(today: date, coverage: DiaryCoverage) -> list[TimeRange]:
    first, last = coverage.first_date, coverage.last_date
    if first is None or last is None:
        return []
    span = (last - first).days
    if span < 180:
        if span < 1:
            return [TimeRange(first, last, "全部日记")]
        midpoint = first + timedelta(days=span // 2)
        return [
            TimeRange(midpoint + timedelta(days=1), last, "后半段"),
            TimeRange(first, midpoint, "前半段", role="comparison"),
        ]
    return _window_ranges(
        today,
        coverage,
        90,
        comparison_days=90,
        label="近三个月",
        comparison_label="前三个月",
    )


def default_resolution(question: str, now: datetime, coverage: DiaryCoverage) -> ResolvedTime:
    """Default range by question type (design §4.5.2) when no explicit time cue won."""
    today = _hk_date(now)
    question_type = _question_type(question)
    if coverage.count == 0 or coverage.first_date is None or coverage.last_date is None:
        return ResolvedTime(
            ranges=[],
            question_type=question_type,
            confidence="low",
            reason="日记还没有内容。",
        )
    if question_type == "meta":
        return ResolvedTime(
            ranges=[],
            question_type="meta",
            confidence="high",
            reason="这个问题不需要日记范围。",
        )
    if question_type == "growth":
        ranges = _growth_ranges(today, coverage)
        confidence = "medium" if len(ranges) == 2 else "low"
        return ResolvedTime(
            ranges=ranges,
            question_type="growth",
            confidence=confidence,
            reason="默认：近三个月对比前三个月，日记不够长就按中点分成两段。",
        )
    if question_type == "mood":
        if any(word in question for word in _PAST_EVENT_WORDS):
            return ResolvedTime(
                ranges=_window_ranges(today, coverage, 90, label="近三个月"),
                question_type="mood",
                confidence="medium",
                reason="问题指向过去的具体事件，默认放宽到近三个月。",
            )
        ranges, days = _mood_ranges(today, coverage)
        return ResolvedTime(
            ranges=ranges,
            question_type="mood",
            confidence="medium",
            reason=f"默认：近 {days} 天对比前 {days} 天。",
        )
    if question_type in {"achievement", "failure"}:
        return ResolvedTime(
            ranges=_window_ranges(today, coverage, 90, label="近三个月"),
            question_type=question_type,
            confidence="medium",
            reason="默认：近三个月。",
        )
    if question_type == "fact":
        return ResolvedTime(
            ranges=[TimeRange(coverage.first_date, coverage.last_date, "全部日记")],
            question_type="fact",
            confidence="medium",
            reason="没有跟着具体窗口，先在全时段里找关键词；找到多个再问是哪一次。",
        )
    if question_type == "anchor":
        return ResolvedTime(
            ranges=_window_ranges(today, coverage, 90, label="近三个月"),
            question_type="anchor",
            confidence="low",
            clarify="我还没定位到你说的那段时间。你想先聊最近三个月，还是某个具体月份？",
            reason="锚点没有定位到，先用宽范围并说明。",
        )
    return ResolvedTime(
        ranges=_window_ranges(today, coverage, 90, label="近三个月"),
        question_type="ambiguous",
        confidence="low",
        reason="没有明确时间词，先用近三个月并在回答里说明。",
    )


def shift_previous(
    question: str,
    previous: list[TimeRange] | None,
    coverage: DiaryCoverage,
    now: datetime,
) -> ResolvedTime | None:
    """Handle 那后来呢 / 再往前 / 那段时间; only the primary range moves."""
    if not previous:
        return None
    text = re.sub(r"\s+", "", question or "")
    forward = any(
        word in text for word in ("那后来呢", "后来呢", "然后呢", "接着呢", "之后呢", "后来又")
    )
    backward = any(word in text for word in ("再往前", "往前", "之前呢", "前面呢", "更早"))
    inherit = any(
        word in text for word in ("那段时间", "这段时间", "那时候", "那个时候", "那阵子")
    )
    if not (forward or backward or inherit):
        return None
    if inherit:
        return ResolvedTime(
            ranges=[TimeRange(item.start, item.end, item.label, item.role) for item in previous],
            question_type="ambiguous",
            confidence="high",
            reason="完全继承上一轮的范围。",
        )

    primary_index = next(
        (index for index, item in enumerate(previous) if item.role == "primary"), 0
    )
    primary = previous[primary_index]
    length = (primary.end - primary.start).days
    today = _hk_date(now)
    if forward:
        start = primary.end + timedelta(days=1)
        end = min(start + timedelta(days=length), today)
        label = "之后的一段"
    else:
        end = primary.start - timedelta(days=1)
        start = end - timedelta(days=length)
        label = "之前的一段"
    if start > end:
        return None
    shifted = _clamp_range(TimeRange(start, end, label), coverage)
    if shifted is None:
        return None
    ranges = [TimeRange(item.start, item.end, item.label, item.role) for item in previous]
    ranges[primary_index] = shifted
    return ResolvedTime(
        ranges=ranges,
        question_type="ambiguous",
        confidence="high",
        reason="只平移上一轮的 primary 范围，comparison 不跟随。",
    )


async def resolve_time(
    question: str,
    coverage: DiaryCoverage,
    previous_ranges: list[TimeRange] | None,
    engine: ChatEngine,
    now: datetime | None = None,
    card_range: TimeRange | None = None,
) -> ResolvedTime:
    moment = now or datetime.now(HK)
    question_type = _question_type(question)
    if coverage.count == 0 or coverage.first_date is None or coverage.last_date is None:
        return ResolvedTime(
            ranges=[],
            question_type=question_type,
            confidence="low",
            reason="日记还没有内容。",
        )

    explicit = parse_explicit_ranges(question, moment)
    if explicit is not None:
        ranges = [
            item
            for item in (_clamp_range(candidate, coverage) for candidate in explicit)
            if item is not None
        ]
        if not ranges:
            return ResolvedTime(
                ranges=[],
                question_type=question_type,
                confidence="high",
                reason=(
                    "问题里的时间不在日记覆盖内："
                    f"{coverage.first_date.isoformat()}–{coverage.last_date.isoformat()}。"
                ),
            )
        if any(word in question for word in _FOLLOW_UP_WORDS) and len(ranges) < 3:
            last_end = max(item.end for item in ranges)
            start = last_end + timedelta(days=1)
            end = min(start + timedelta(days=90), coverage.last_date or start)
            if start <= end:
                ranges.append(
                    TimeRange(start, end, "之后的一段时间", role="context")
                )
        return ResolvedTime(
            ranges=ranges,
            question_type=question_type,
            confidence="high",
            reason="按问题里的明确时间解析。",
        )

    shifted = shift_previous(question, previous_ranges, coverage, moment)
    if shifted is not None:
        return shifted

    fallback = default_resolution(question, moment, coverage)
    if question_type not in {"anchor", "ambiguous"}:
        return fallback

    try:
        draft = await asyncio.wait_for(
            engine.resolve_time(
                question, coverage, previous_ranges, card_range=card_range
            ),
            timeout=TIME_PARSE_TIMEOUT,
        )
    except Exception:
        fallback.reason = f"{fallback.reason} 模型时间解析失败，使用默认范围。"
        return fallback

    if draft is None:
        fallback.reason = f"{fallback.reason} 模型没有返回结果，使用默认范围。"
        return fallback
    if len(draft.ranges) > MAX_RANGES:
        fallback.reason = f"{fallback.reason} 模型返回超过 {MAX_RANGES} 段范围，使用默认范围。"
        return fallback

    ranges = [
        item
        for item in (_clamp_range(candidate, coverage) for candidate in draft.ranges)
        if item is not None
    ]
    if not ranges:
        if draft.clarify:
            return ResolvedTime(
                ranges=[],
                question_type=draft.question_type or question_type,
                confidence="low",
                clarify=draft.clarify,
                reason="模型需要用户补充时间信息。",
            )
        fallback.reason = f"{fallback.reason} 模型没有给出可用范围，使用默认范围。"
        return fallback

    return ResolvedTime(
        ranges=ranges,
        question_type=draft.question_type or question_type,
        confidence=draft.confidence,
        clarify=draft.clarify,
        reason="模型按锚点或模糊表达解析。",
    )
