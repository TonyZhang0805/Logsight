from __future__ import annotations

import asyncio
import threading
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.cards.generator import CardGenerator
from app.chat.schemas import CardDraft, ChatEvidenceDraft
from app.core.db import SessionLocal
from app.core.hash import hash_content
from app.main import app
from app.models import DiaryMeta, Entry, RecentCard
from app.services.diary import bump_revision, get_or_create_meta, get_revision


def _entry(day: date, content: str) -> Entry:
    return Entry(entry_date=day, content=content, content_hash=hash_content(content))


class _SlowCardEngine:
    engine_mode = "mock"

    def __init__(self, entry_id: str, quote: str) -> None:
        self.entry_id = entry_id
        self.quote = quote
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def card(self, prompt: str) -> CardDraft:
        self.started.set()
        await self.release.wait()
        return CardDraft(
            observation="这是清除前生成的旧卡。",
            suggestions=["想聊聊那天吗？", "要不要从那天说起？"],
            evidence=[ChatEvidenceDraft(entry_id=self.entry_id, quote=self.quote)],
        )


class _OutOfRangeCardEngine:
    engine_mode = "mock"

    def __init__(self, entry_id: str, quote: str) -> None:
        self.entry_id = entry_id
        self.quote = quote

    async def card(self, prompt: str) -> CardDraft:
        return CardDraft(
            observation="这几天你一直在记录。",
            suggestions=["想多聊一点吗？", "要不要从这天说起？"],
            evidence=[ChatEvidenceDraft(entry_id=self.entry_id, quote=self.quote)],
        )


@pytest.mark.asyncio
async def test_delete_all_invalidates_in_flight_card_generation(client, db):
    content = "清除前旧日记的私密内容。"
    old = _entry(date(2026, 12, 10), content)
    db.add(old)
    db.flush()
    old_revision = bump_revision(db)
    db.commit()

    engine = _SlowCardEngine(old.id, content)
    generator = CardGenerator(SessionLocal, engine=engine)
    task = asyncio.create_task(generator.generate(old_revision))
    try:
        await asyncio.wait_for(engine.started.wait(), timeout=2)
        assert client.delete("/api/data").status_code == 204

        session = SessionLocal()
        try:
            meta = session.get(DiaryMeta, 1)
            assert meta is not None
            assert meta.revision > old_revision
            wiped_revision = meta.revision
            new = _entry(date(2026, 12, 17), "清除后新写的日记。")
            session.add(new)
            session.flush()
            new_revision = bump_revision(session)
            session.commit()
        finally:
            session.close()
        assert new_revision > wiped_revision
    finally:
        engine.release.set()
        card = await asyncio.wait_for(task, timeout=2)

    assert card is None
    session = SessionLocal()
    try:
        assert session.scalar(select(func.count()).select_from(RecentCard)) == 0
        meta = session.get(DiaryMeta, 1)
        assert meta is not None
        assert meta.revision == new_revision
        assert meta.generating_revision is None
    finally:
        session.close()


@pytest.mark.asyncio
async def test_a_stale_generation_cannot_steal_the_current_generation_lock(db):
    content = "这是当前 revision 的唯一一篇日记。"
    entry = _entry(date(2026, 12, 10), content)
    db.add(entry)
    db.flush()
    first_revision = bump_revision(db)
    db.commit()
    session = SessionLocal()
    try:
        second_revision = bump_revision(session)
        session.commit()
    finally:
        session.close()

    current_engine = _SlowCardEngine(entry.id, content)
    stale_engine = _SlowCardEngine(entry.id, content)
    current_task = asyncio.create_task(
        CardGenerator(SessionLocal, engine=current_engine).generate(second_revision)
    )
    stale_task: asyncio.Task | None = None
    try:
        await asyncio.wait_for(current_engine.started.wait(), timeout=2)
        stale_task = asyncio.create_task(
            CardGenerator(SessionLocal, engine=stale_engine).generate(first_revision)
        )
        stale_card = await asyncio.wait_for(stale_task, timeout=2)
        assert stale_card is None
        assert not stale_engine.started.is_set()
    finally:
        current_engine.release.set()
        stale_engine.release.set()
        if stale_task is not None and not stale_task.done():
            stale_task.cancel()
        await asyncio.wait_for(current_task, timeout=2)

    assert current_task.result() is not None
    assert current_task.result().diary_revision == second_revision


def test_bump_revision_does_not_use_a_stale_loaded_meta(db):
    first = SessionLocal()
    second = SessionLocal()
    try:
        get_or_create_meta(first)
        first.commit()
        first_meta = first.get(DiaryMeta, 1)
        second_meta = second.get(DiaryMeta, 1)
        assert first_meta.revision == 0
        assert second_meta.revision == 0

        assert bump_revision(first) == 1
        first.commit()
        # `second` has the old revision in its identity map. The next increment
        # must still be based on the database value, not on that stale copy.
        assert bump_revision(second) == 2
        second.commit()
    finally:
        first.close()
        second.close()

    check = SessionLocal()
    try:
        assert get_revision(check) == 2
    finally:
        check.close()


def test_recent_card_evidence_must_stay_inside_its_range(db):
    base = date(2026, 12, 8)
    entries = []
    for index in range(10):
        entry = _entry(base + timedelta(days=index), f"第 {index} 篇测试日记，编号 {index}。")
        db.add(entry)
        entries.append(entry)
    db.commit()
    target = entries[2]  # 2026-12-10: in the prompt context, outside the latest-5 range.

    card = asyncio.run(
        CardGenerator(
            SessionLocal,
            engine=_OutOfRangeCardEngine(target.id, target.content),
            now_fn=lambda: datetime(2026, 12, 17, tzinfo=timezone.utc),
        ).generate()
    )

    assert card is not None
    start = date.fromisoformat(card.range_json["start"])
    end = date.fromisoformat(card.range_json["end"])
    assert start == date(2026, 12, 13)
    assert end == date(2026, 12, 17)
    assert card.evidence_json
    assert all(start <= date.fromisoformat(item["entry_date"]) <= end for item in card.evidence_json)


def _parallel_posts(days: list[str]) -> list[int]:
    barrier = threading.Barrier(len(days))
    statuses: list[int | None] = [None] * len(days)
    errors: list[BaseException | None] = [None] * len(days)

    def worker(index: int, day: str) -> None:
        client = TestClient(app)
        try:
            barrier.wait(timeout=5)
            response = client.post(
                "/api/entries",
                json={"entry_date": day, "content": f"并发测试日记 {index}。"},
            )
            statuses[index] = response.status_code
        except BaseException as exc:  # thread exceptions must surface in the test
            errors[index] = exc

    threads = [threading.Thread(target=worker, args=(index, day)) for index, day in enumerate(days)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()
    assert errors == [None] * len(days), errors
    return [int(status) for status in statuses if status is not None]


def test_concurrent_posts_for_the_same_day_return_one_conflict(client):
    statuses = _parallel_posts(["2026-06-01", "2026-06-01"])

    assert sorted(statuses) == [201, 409]
    assert len(client.get("/api/entries").json()) == 1


def test_concurrent_first_posts_create_one_meta_and_increment_twice(db):
    statuses = _parallel_posts(["2026-06-01", "2026-06-02"])

    assert statuses == [201, 201]
    assert db.scalar(select(func.count()).select_from(DiaryMeta)) == 1
    assert db.scalar(select(func.count()).select_from(Entry)) == 2
    db.expire_all()
    assert get_revision(db) == 2
