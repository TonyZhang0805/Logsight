from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.chat.context import HISTORY_MAX_MESSAGES, build_context, count_tokens
from app.chat.retrieval import entries_in_ranges, get_entry, search_entries
from app.chat.schemas import TimeRange
from app.core.hash import hash_content
from app.models import Conversation, Entry, Message, RecentCard

JUNE = TimeRange(date(2026, 6, 1), date(2026, 6, 30), "六月")
SEPTEMBER = TimeRange(date(2026, 9, 1), date(2026, 9, 30), "九月")
BUDGET = 48000

_DIGEST_ID = re.compile(r"^- \[([0-9a-f-]{36})\] ", re.MULTILINE)


def add_entry(db, day: str, content: str) -> Entry:
    entry = Entry(
        entry_date=date.fromisoformat(day),
        content=content,
        content_hash=hash_content(content),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def june_story(db) -> list[Entry]:
    return [
        add_entry(db, "2026-06-01", "社区花园今天开了第一次志愿者例会。我负责整理工具间。"),
        add_entry(db, "2026-06-12", "社区旧书交换会开张了。我换回一本植物图鉴，回家路上都在翻。"),
        add_entry(db, "2026-06-20", "傍晚沿着河堤慢慢走了一圈，听见合唱队在排练。"),
    ]


def test_count_tokens_uses_ceil_of_chars_over_1_6():
    assert count_tokens("") == 0
    assert count_tokens("a" * 8) == 5
    assert count_tokens("日" * 16) == 10
    assert count_tokens("x") == 1


def test_entries_in_ranges_uses_union_in_date_order(db):
    first = add_entry(db, "2026-06-01", "六月第一天。")
    second = add_entry(db, "2026-06-30", "六月最后一天。")
    july = add_entry(db, "2026-07-15", "七月不在范围里。")
    september = add_entry(db, "2026-09-05", "九月在第二段范围里。")

    found = entries_in_ranges(db, [JUNE, SEPTEMBER])

    assert [entry.id for entry in found] == [first.id, second.id, september.id]
    assert july.id not in {entry.id for entry in found}
    assert entries_in_ranges(db, []) == []


def test_search_entries_falls_back_to_like_for_chinese_and_filters_ranges(db):
    english = add_entry(db, "2026-06-02", "hello diary")
    chinese = add_entry(db, "2026-06-03", "六月的雨下个不停。")
    outside = add_entry(db, "2026-07-02", "六月之后我换了工作。")

    # FTS handles the English token.
    assert [entry.id for entry in search_entries(db, "hello")] == [english.id]
    # FTS5 does not segment Chinese, so the LIKE fallback must still find it.
    hits = search_entries(db, "六月")
    assert {entry.id for entry in hits} == {chinese.id, outside.id}
    assert [entry.id for entry in search_entries(db, "六月", [JUNE])] == [chinese.id]
    assert search_entries(db, "六月", [SEPTEMBER]) == []
    assert search_entries(db, "六月", [JUNE], limit=0) == []
    assert search_entries(db, "") == []


def test_get_entry_returns_existing_and_none(db):
    entry = add_entry(db, "2026-06-01", "今天开始实习。")

    assert get_entry(db, entry.id).id == entry.id
    assert get_entry(db, "missing-id") is None
    assert get_entry(db, "  ") is None


def test_full_context_includes_all_range_entries_and_excludes_outside(db):
    june_entries = june_story(db)
    july = add_entry(db, "2026-07-15", "七月的一句独有的话。")

    ctx = build_context(db, [JUNE], "六月我在干嘛？", [], None, BUDGET)

    assert ctx.mode == "full"
    assert ctx.token_estimate == count_tokens(ctx.text)
    assert ctx.seen_ids == {entry.id for entry in june_entries}
    assert [entry.id for entry in ctx.entries] == [entry.id for entry in june_entries]
    assert "【日记覆盖】" in ctx.text
    assert "2026-06-01" in ctx.text
    for entry in june_entries:
        assert f"[{entry.id}]" in ctx.text
        assert entry.content in ctx.text
    assert july.id not in ctx.text
    assert "七月的一句独有的话" not in ctx.text
    # Coverage may name the global last date, but the out-of-range entry itself is never rendered.
    assert f"[{july.id}] 2026-07-15" not in ctx.text


def test_full_context_includes_card_hint_and_last_20_history_messages(db):
    june_story(db)
    card = RecentCard(
        diary_revision=1,
        observation="这两周你三次提到项目",
        suggestions_json=["项目最近怎么样？"],
        evidence_json=[{"entry_id": "card-hint-id", "quote": "卡片上的提示"}],
        range_json={},
    )
    conversation = Conversation(title="测试会话")
    db.add_all([card, conversation])
    db.commit()
    db.refresh(conversation)
    started_at = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    for index in range(1, 26):
        db.add(
            Message(
                conversation_id=conversation.id,
                role="user" if index % 2 else "assistant",
                content=f"消息 {index}",
                created_at=started_at + timedelta(seconds=index),
            )
        )
    db.commit()
    conversation = db.scalar(select(Conversation).where(Conversation.id == conversation.id))
    history = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at, Message.id)
        ).all()
    )

    ctx = build_context(db, [JUNE], "六月我在干嘛？", history, card, BUDGET)

    assert ctx.mode == "full"
    assert "这两周你三次提到项目" in ctx.text
    assert "只是提示，不是日记证据" in ctx.text
    assert "card-hint-id" in ctx.text
    assert "card-hint-id" not in ctx.seen_ids
    assert "用户：消息 5" not in ctx.text
    assert "用户：消息 25" in ctx.text
    assert len(history) == 25
    assert HISTORY_MAX_MESSAGES == 20


def test_compact_mode_keeps_digest_even_when_budget_is_tiny(db):
    june_entries = june_story(db)

    ctx = build_context(db, [JUNE], "六月", [], None, budget_tokens=1)

    assert ctx.mode == "compact"
    assert ctx.token_estimate == count_tokens(ctx.text)
    assert ctx.seen_ids == set()
    assert ctx.entries == []
    digest_ids = _DIGEST_ID.findall(ctx.text)
    assert digest_ids, ctx.text
    assert set(digest_ids) == {entry.id for entry in june_entries}
    assert all(digest_id not in ctx.seen_ids for digest_id in digest_ids)


def test_compact_mode_shows_six_representatives_and_full_fts_hits(db):
    entries: list[Entry] = []
    rain = "那天下雨，我在窗边坐了很久，听着雨声想起刚搬来时的不安和慢慢安定下来的感觉。" * 2
    for day in range(1, 31):
        body = rain if day <= 3 else "项目推进中遇到了不少问题，但我一点点解决了。" * 8
        entries.append(
            add_entry(
                db,
                f"2026-06-{day:02d}",
                f"六月第{day}次记录。{body}",
            )
        )

    ctx = build_context(db, [JUNE], "下雨那天我在干嘛？", [], None, budget_tokens=3000)

    assert ctx.mode == "compact"
    digest_ids = _DIGEST_ID.findall(ctx.text)
    # At most six representatives for one month.
    assert 1 <= len(digest_ids) <= 6
    # The entries whose full text is rendered are the only evidence-valid ids.
    assert ctx.seen_ids == {entry.id for entry in entries[:3]}
    assert {entry.id for entry in ctx.entries} == ctx.seen_ids
    for hit in entries[:3]:
        assert hit.content in ctx.text
    # Digest-only entries are never valid evidence.
    assert set(digest_ids) - ctx.seen_ids
    assert all(digest_id in {entry.id for entry in entries} for digest_id in digest_ids)
    # The digest is date + first 80 chars, not full text.
    assert "六月第1次记录。" in ctx.text
    assert len(entries[0].content) > 80
