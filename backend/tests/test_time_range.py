from datetime import date, datetime, timezone

import pytest

from app.chat.schemas import ResolvedTime, TimeRange, TimeResolutionDraft
from app.chat.time_range import (
    default_resolution,
    parse_explicit_ranges,
    resolve_time,
    shift_previous,
)
from app.engine import _time_resolution_prompt
from app.services.diary import DiaryCoverage

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
COV = DiaryCoverage(
    date(2026, 6, 1),
    date(2026, 12, 3),
    121,
    {"2026-06": 20, "2026-12": 3},
)


class FakeTimeEngine:
    def __init__(self, draft: TimeResolutionDraft | None = None, error: Exception | None = None):
        self.calls = 0
        self.draft = draft
        self.error = error
        self.card_ranges = []

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        self.card_ranges.append(card_range)
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.draft is not None:
            return self.draft
        return TimeResolutionDraft(
            ranges=[TimeRange(date(2026, 6, 1), date(2026, 6, 14), "刚来新城市")],
            question_type="anchor",
            confidence="medium",
        )


# ---------- explicit parsing ----------


def test_explicit_june_and_two_ranges():
    june = parse_explicit_ranges("六月我在干嘛？", NOW)
    assert june[0].start.isoformat() == "2026-06-01"
    assert june[0].end.isoformat() == "2026-06-30"
    two = parse_explicit_ranges("六月和九月比，我有什么变化？", NOW)
    assert len(two) == 2 and two[1].start.month == 9
    assert two[0].role == "primary" and two[1].role == "comparison"


def test_explicit_iso_and_natural_dates():
    iso_day = parse_explicit_ranges("2026-06-12 那天", NOW)
    assert (iso_day[0].start, iso_day[0].end) == (date(2026, 6, 12), date(2026, 6, 12))
    iso_month = parse_explicit_ranges("聊聊 2026-06", NOW)
    assert (iso_month[0].start, iso_month[0].end) == (date(2026, 6, 1), date(2026, 6, 30))
    year_month = parse_explicit_ranges("2026年6月", NOW)
    assert (year_month[0].start, year_month[0].end) == (date(2026, 6, 1), date(2026, 6, 30))
    month_day = parse_explicit_ranges("11月25日那天", NOW)
    assert (month_day[0].start, month_day[0].end) == (date(2026, 11, 25), date(2026, 11, 25))


def test_explicit_relative_tokens():
    last_month = parse_explicit_ranges("上个月是不是很累？", NOW)
    assert (last_month[0].start, last_month[0].end) == (date(2026, 11, 1), date(2026, 11, 30))
    this_week = parse_explicit_ranges("这周怎么样", NOW)
    assert (this_week[0].start, this_week[0].end) == (date(2026, 11, 30), date(2026, 12, 6))
    last_week = parse_explicit_ranges("上周呢", NOW)
    assert (last_week[0].start, last_week[0].end) == (date(2026, 11, 23), date(2026, 11, 29))
    today = parse_explicit_ranges("今天", NOW)[0]
    assert (today.start, today.end) == (date(2026, 12, 6), date(2026, 12, 6))
    yesterday = parse_explicit_ranges("昨天", NOW)[0]
    assert (yesterday.start, yesterday.end) == (date(2026, 12, 5), date(2026, 12, 5))
    recent = parse_explicit_ranges("最近3天", NOW)[0]
    assert (recent.start, recent.end) == (date(2026, 12, 4), date(2026, 12, 6))
    past = parse_explicit_ranges("过去3个月", NOW)[0]
    assert (past.start, past.end) == (date(2026, 10, 1), date(2026, 12, 6))


def test_explicit_from_to_and_natural_range():
    with_cong = parse_explicit_ranges("从六月到八月我都在实习", NOW)
    assert len(with_cong) == 1
    assert (with_cong[0].start, with_cong[0].end) == (date(2026, 6, 1), date(2026, 8, 31))
    without_cong = parse_explicit_ranges("九月到十一月", NOW)
    assert len(without_cong) == 1
    assert (without_cong[0].start, without_cong[0].end) == (date(2026, 9, 1), date(2026, 11, 30))


def test_explicit_limits_to_three_ranges_and_returns_none_without_time():
    ranges = parse_explicit_ranges("六月、七月、八月和九月", NOW)
    assert len(ranges) == 3
    assert parse_explicit_ranges("我最近心情怎么样？", NOW) is None
    assert parse_explicit_ranges("", NOW) is None


# ---------- defaults ----------


def test_default_mood_is_14_days_vs_previous_14():
    result = default_resolution("我最近心情怎么样？", NOW, COV)
    assert result.question_type == "mood"
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 11, 23),
        date(2026, 12, 3),
    )
    assert "14" in result.ranges[0].label
    assert result.ranges[1].role == "comparison"
    assert (result.ranges[1].start, result.ranges[1].end) == (
        date(2026, 11, 9),
        date(2026, 11, 22),
    )


def test_default_mood_widens_to_30_days_when_sparse():
    sparse = DiaryCoverage(date(2026, 11, 1), date(2026, 12, 3), 2, {"2026-11": 1, "2026-12": 1})
    result = default_resolution("我最近心情怎么样？", NOW, sparse)
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 11, 7),
        date(2026, 12, 3),
    )
    assert "30" in result.ranges[0].label
    assert (result.ranges[1].start, result.ranges[1].end) == (
        date(2026, 11, 1),
        date(2026, 11, 6),
    )


def test_default_growth_is_90_days_vs_previous_90():
    result = default_resolution("我是不是更自信了？", NOW, COV)
    assert result.question_type == "growth"
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 9, 8),
        date(2026, 12, 3),
    )
    assert result.ranges[1].role == "comparison"
    assert (result.ranges[1].start, result.ranges[1].end) == (
        date(2026, 6, 10),
        date(2026, 9, 7),
    )


def test_default_growth_splits_short_coverage_in_half():
    short = DiaryCoverage(date(2026, 6, 1), date(2026, 9, 30), 40, {"2026-06": 10})
    result = default_resolution("我有没有变？", NOW, short)
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 8, 1),
        date(2026, 9, 30),
    )
    assert (result.ranges[1].start, result.ranges[1].end) == (
        date(2026, 6, 1),
        date(2026, 7, 31),
    )


def test_default_fact_uses_full_coverage():
    result = default_resolution("那次面试怎么样？", NOW, COV)
    assert result.question_type == "fact"
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 6, 1),
        date(2026, 12, 3),
    )


def test_default_achievement_and_failure_use_90_days():
    achievement = default_resolution("我做成过什么？", NOW, COV)
    assert achievement.question_type == "achievement"
    assert (achievement.ranges[0].start, achievement.ranges[0].end) == (
        date(2026, 9, 8),
        date(2026, 12, 3),
    )
    failure = default_resolution("那次失败是怎么回事？", NOW, COV)
    assert failure.question_type == "failure"
    assert failure.ranges[0].start == date(2026, 9, 8)


def test_default_ambiguous_uses_90_days():
    result = default_resolution("随便看看", NOW, COV)
    assert result.question_type == "ambiguous"
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 9, 8),
        date(2026, 12, 3),
    )
    assert result.confidence == "low"


def test_default_meta_needs_no_range_and_empty_coverage_yields_none():
    meta = default_resolution("你能做什么？", NOW, COV)
    assert meta.question_type == "meta" and meta.ranges == []
    empty = default_resolution("我最近心情怎么样？", NOW, DiaryCoverage(None, None, 0, {}))
    assert empty.ranges == [] and empty.confidence == "low"


# ---------- multi-turn shifts ----------


def test_shift_forward_moves_only_primary():
    previous = [
        TimeRange(date(2026, 9, 1), date(2026, 9, 30), "九月", role="primary"),
        TimeRange(date(2026, 6, 1), date(2026, 6, 30), "六月", role="comparison"),
    ]
    result = shift_previous("那后来呢？", previous, COV, NOW)
    assert result is not None
    primary = next(item for item in result.ranges if item.role == "primary")
    comparison = next(item for item in result.ranges if item.role == "comparison")
    assert (primary.start, primary.end) == (date(2026, 10, 1), date(2026, 10, 30))
    assert (comparison.start, comparison.end) == (date(2026, 6, 1), date(2026, 6, 30))


def test_shift_backward_clamps_to_first_date():
    previous = [TimeRange(date(2026, 7, 1), date(2026, 7, 30), "七月")]
    result = shift_previous("再往前看看", previous, DiaryCoverage(date(2026, 6, 1), None, 10, {}), NOW)
    assert result is not None
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 6, 1),
        date(2026, 6, 30),
    )


def test_shift_inherits_whole_previous_range_for_that_period():
    previous = [
        TimeRange(date(2026, 9, 1), date(2026, 9, 30), "九月"),
        TimeRange(date(2026, 6, 1), date(2026, 6, 30), "六月", role="comparison"),
    ]
    result = shift_previous("那段时间呢？", previous, COV, NOW)
    assert result is not None
    assert [item.model_dump() for item in result.ranges] == [
        item.model_dump() for item in previous
    ]


def test_shift_without_previous_or_beyond_coverage_returns_none():
    assert shift_previous("那后来呢", [], COV, NOW) is None
    assert shift_previous("那后来呢", None, COV, NOW) is None
    december = [TimeRange(date(2026, 12, 1), date(2026, 12, 3), "十二月")]
    assert shift_previous("那后来呢", december, COV, NOW) is None


# ---------- resolve_time orchestration ----------


@pytest.mark.asyncio
async def test_anchor_uses_engine_fallback():
    engine = FakeTimeEngine()
    result = await resolve_time("刚来新城市那会儿", COV, None, engine, NOW)
    assert engine.calls == 1 and result.ranges
    assert result.ranges[0].start == date(2026, 6, 1)
    assert result.question_type == "anchor"


@pytest.mark.asyncio
async def test_explicit_range_skips_engine_and_clamps_to_coverage():
    engine = FakeTimeEngine()
    result = await resolve_time("六月我在干嘛？", COV, None, engine, NOW)
    assert engine.calls == 0
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 6, 1),
        date(2026, 6, 30),
    )
    assert result.confidence == "high"


@pytest.mark.asyncio
async def test_out_of_coverage_explicit_range_returns_no_ranges():
    engine = FakeTimeEngine()
    result = await resolve_time("去年生日怎么过的？", COV, None, engine, NOW)
    assert result.ranges == []
    assert engine.calls == 0
    assert "2026-06-01" in result.reason


@pytest.mark.asyncio
async def test_engine_error_falls_back_to_default_window():
    engine = FakeTimeEngine(error=RuntimeError("boom"))
    result = await resolve_time("刚来新城市那会儿", COV, None, engine, NOW)
    assert engine.calls == 1
    assert result.ranges[0].start == date(2026, 9, 8)
    assert result.confidence == "low"


@pytest.mark.asyncio
async def test_engine_ranges_are_swapped_and_clamped_to_coverage():
    engine = FakeTimeEngine(
        draft=TimeResolutionDraft(
            ranges=[
                TimeRange(date(2026, 9, 30), date(2026, 9, 1), "九月"),
                TimeRange(date(2026, 12, 1), date(2026, 12, 31), "十二月"),
            ],
            question_type="anchor",
            confidence="medium",
        )
    )
    result = await resolve_time("开学那阵子", COV, None, engine, NOW)
    assert len(result.ranges) == 2
    assert (result.ranges[0].start, result.ranges[0].end) == (
        date(2026, 9, 1),
        date(2026, 9, 30),
    )
    assert (result.ranges[1].start, result.ranges[1].end) == (
        date(2026, 12, 1),
        date(2026, 12, 3),
    )


@pytest.mark.asyncio
async def test_engine_more_than_three_ranges_falls_back():
    engine = FakeTimeEngine(
        draft=TimeResolutionDraft(
            ranges=[
                TimeRange(date(2026, month, 1), date(2026, month, 28), f"{month}月")
                for month in (6, 7, 8, 9)
            ],
            question_type="anchor",
            confidence="high",
        )
    )
    result = await resolve_time("开学那阵子", COV, None, engine, NOW)
    assert result.confidence == "low"
    assert result.ranges[0].start == date(2026, 9, 8)


@pytest.mark.asyncio
async def test_engine_clarify_is_preserved_when_no_ranges():
    draft = TimeResolutionDraft(
        ranges=[],
        question_type="anchor",
        confidence="low",
        clarify="你指的是哪一段时间？",
    )
    result = await resolve_time("开学之后", COV, None, FakeTimeEngine(draft=draft), NOW)
    assert result.ranges == []
    assert result.clarify == "你指的是哪一段时间？"
    assert result.question_type == "anchor"


@pytest.mark.asyncio
async def test_card_range_hint_reaches_engine_without_overriding_explicit_date():
    hint = TimeRange(date(2026, 9, 1), date(2026, 9, 30), "九月")
    engine = FakeTimeEngine()

    await resolve_time(
        "我熬到凌晨背公式，考场上还是没想起来，能安慰安慰我吗？",
        COV,
        None,
        engine,
        NOW,
        card_range=hint,
    )

    assert engine.card_ranges == [hint]

    explicit_engine = FakeTimeEngine()
    result = await resolve_time(
        "9月15日我在干嘛？", COV, None, explicit_engine, NOW, card_range=hint
    )
    assert explicit_engine.calls == 0
    assert result.ranges[0].start == date(2026, 9, 15)


def test_time_resolution_prompt_adds_card_anchor_only_with_a_hint():
    without_hint = _time_resolution_prompt(
        "我熬到凌晨背公式……", "【日记覆盖】", [], "2026-12-17"
    )
    with_hint = _time_resolution_prompt(
        "我熬到凌晨背公式……",
        "【日记覆盖】",
        [],
        "2026-12-17",
        TimeRange(date(2026, 12, 12), date(2026, 12, 12), "最近更新"),
    )

    assert "最近卡时间提示" not in without_hint
    assert "2026-12-12" in with_hint
    assert "不是日记证据" in with_hint
    assert "这几周" in with_hint
    assert "上一轮已用范围" in with_hint


@pytest.mark.asyncio
async def test_follow_up_shift_skips_engine():
    previous = [TimeRange(date(2026, 9, 1), date(2026, 9, 30), "九月")]
    engine = FakeTimeEngine()
    result = await resolve_time("那后来呢？", COV, previous, engine, NOW)
    assert engine.calls == 0
    assert result.ranges[0].start == date(2026, 10, 1)


@pytest.mark.asyncio
async def test_resolve_time_without_diary_returns_empty_ranges():
    result = await resolve_time(
        "六月我在干嘛？",
        DiaryCoverage(None, None, 0, {}),
        None,
        FakeTimeEngine(),
        NOW,
    )
    assert result.ranges == []


def test_resolved_time_schema_has_reason_field():
    assert ResolvedTime(ranges=[], question_type="meta", confidence="high").reason == ""


@pytest.mark.asyncio
async def test_explicit_past_with_follow_up_adds_context_range():
    result = await resolve_time(
        "八月和朋友闹僵之后，我们后来是怎么和好的？",
        COV,
        [],
        FakeTimeEngine(),
        NOW,
    )
    assert result.question_type in {"ambiguous", "fact"}
    assert result.ranges[0].start == date(2026, 8, 1)
    assert any(span.role == "context" and span.start == date(2026, 9, 1) for span in result.ranges)
    assert any(span.start <= date(2026, 11, 2) <= span.end for span in result.ranges)


@pytest.mark.asyncio
async def test_mood_about_a_past_event_uses_a_wide_window():
    result = await resolve_time(
        "膝盖疼了半个月，从医院出来时我是什么心情？",
        COV,
        [],
        FakeTimeEngine(),
        NOW,
    )
    assert result.question_type == "mood"
    assert any(span.start <= date(2026, 9, 13) <= span.end for span in result.ranges)
    assert result.ranges[0].start <= date(2026, 9, 13)


def test_explicit_same_month_day_range_without_repeating_month():
    ranges = parse_explicit_ranges("10月16日到19日我去了哪里？", NOW)
    assert len(ranges) == 1
    assert (ranges[0].start, ranges[0].end) == (date(2026, 10, 16), date(2026, 10, 19))


def test_failed_from_to_does_not_swallow_month_points():
    ranges = parse_explicit_ranges(
        "从七月刷到 AI 产品经理的分享，到十一月决定转方向，中间发生了什么？",
        NOW,
    )
    assert [(item.start, item.end) for item in ranges] == [
        (date(2026, 7, 1), date(2026, 7, 31)),
        (date(2026, 11, 1), date(2026, 11, 30)),
    ]


def test_relative_year_month_binds_to_its_month():
    last_december = parse_explicit_ranges("去年12月我写了什么？", NOW)
    assert len(last_december) == 1
    assert (last_december[0].start, last_december[0].end) == (
        date(2025, 12, 1),
        date(2025, 12, 31),
    )

    this_september = parse_explicit_ranges("今年9月我怎么样？", NOW)
    assert len(this_september) == 1
    assert (this_september[0].start, this_september[0].end) == (
        date(2026, 9, 1),
        date(2026, 9, 30),
    )

    chinese_month = parse_explicit_ranges("去年十二月怎么样？", NOW)
    assert len(chinese_month) == 1
    assert (chinese_month[0].start, chinese_month[0].end) == (
        date(2025, 12, 1),
        date(2025, 12, 31),
    )


def test_relative_year_cross_year_range():
    ranges = parse_explicit_ranges("从去年12月到今年2月我怎么样？", NOW)
    assert len(ranges) == 1
    assert (ranges[0].start, ranges[0].end) == (date(2025, 12, 1), date(2026, 2, 28))


def test_explicit_year_same_month_day_range_keeps_the_year():
    ranges = parse_explicit_ranges("2025年10月16日到19日我去了哪里？", NOW)
    assert len(ranges) == 1
    assert (ranges[0].start, ranges[0].end) == (date(2025, 10, 16), date(2025, 10, 19))


@pytest.mark.asyncio
async def test_last_year_month_is_not_reinterpreted_as_this_year():
    engine = FakeTimeEngine()
    result = await resolve_time("去年12月我写了什么？", COV, None, engine, NOW)
    assert result.ranges == []
    assert engine.calls == 0
    assert "2026-06-01" in result.reason


def test_explicit_ranges_keep_the_explicit_year_on_the_right_endpoint():
    day_range = parse_explicit_ranges("2025年10月16日到11月2日我去了哪里？", NOW)
    assert len(day_range) == 1
    assert (day_range[0].start, day_range[0].end) == (
        date(2025, 10, 16),
        date(2025, 11, 2),
    )

    month_range = parse_explicit_ranges("2025年10月到11月", NOW)
    assert len(month_range) == 1
    assert (month_range[0].start, month_range[0].end) == (
        date(2025, 10, 1),
        date(2025, 11, 30),
    )


def test_relative_year_applies_to_connected_months_and_ranges():
    connected = parse_explicit_ranges("去年1月和3月", NOW)
    assert [(item.start, item.end) for item in connected] == [
        (date(2025, 1, 1), date(2025, 1, 31)),
        (date(2025, 3, 1), date(2025, 3, 31)),
    ]

    ranged = parse_explicit_ranges("去年1月到3月", NOW)
    assert len(ranged) == 1
    assert (ranged[0].start, ranged[0].end) == (date(2025, 1, 1), date(2025, 3, 31))


def test_yearless_cross_year_range_does_not_swap_into_a_whole_year():
    ranges = parse_explicit_ranges("12月5号到1月2号", NOW)
    assert len(ranges) == 1
    assert (ranges[0].start, ranges[0].end) == (date(2025, 12, 5), date(2026, 1, 2))

    explicit = parse_explicit_ranges("今年12月到1月", NOW)
    assert len(explicit) == 1
    assert (explicit[0].start, explicit[0].end) == (date(2026, 12, 1), date(2027, 1, 31))


def test_chinese_month_day_with_explicit_year():
    ranges = parse_explicit_ranges("2025年十月十六日", NOW)
    assert len(ranges) == 1
    assert (ranges[0].start, ranges[0].end) == (date(2025, 10, 16), date(2025, 10, 16))


@pytest.mark.asyncio
async def test_year_propagation_does_not_invent_an_in_coverage_range():
    result = await resolve_time(
        "2025年10月16日到11月2日我去了哪里？",
        COV,
        None,
        FakeTimeEngine(),
        NOW,
    )
    assert result.ranges == []
    assert result.confidence == "high"
