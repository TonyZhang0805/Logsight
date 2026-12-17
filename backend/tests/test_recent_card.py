import asyncio
from datetime import datetime, timezone

from app.cards.generator import CardGenerator
from app.cards.prompts import build_card_prompt
from app.chat.schemas import CardDraft, ChatEvidenceDraft
from app.core.db import SessionLocal
from app.models import RecentCard
from app.services.diary import bump_revision


class FakeCardEngine:
    engine_mode = "mock"

    def __init__(self, entry_id: str, quote: str):
        self.entry_id = entry_id
        self.quote = quote
        self.calls = 0

    async def card(self, prompt: str) -> CardDraft:
        self.calls += 1
        return CardDraft(
            observation="这两周你一直在往前推，虽然语气有点紧。",
            suggestions=["我最近是不是太紧了？", "要不要从最近这篇聊起？"],
            evidence=[ChatEvidenceDraft(entry_id=self.entry_id, quote=self.quote, note="最近")],
        )


class BadCardEngine:
    engine_mode = "mock"

    async def card(self, prompt: str) -> CardDraft:
        return CardDraft(observation="", suggestions=[], evidence=[])


def _generator(engine):
    return CardGenerator(
        SessionLocal,
        engine=engine,
        now_fn=lambda: datetime(2026, 12, 6, tzinfo=timezone.utc),
    )


def test_card_prompt_asks_for_warmth_and_answerable_suggestions(story):
    prompt = build_card_prompt([story[0]], story, None)

    assert "亲亲" in prompt
    assert "情感邀请" in prompt
    assert "温柔评价" in prompt
    assert "不要问日期" in prompt
    assert "不要问未来计划" in prompt


def test_card_reused_for_same_revision(story):
    engine = FakeCardEngine(story[0].id, story[0].content)
    generator = _generator(engine)
    first = asyncio.run(generator.ensure_current())
    second = asyncio.run(generator.ensure_current())
    assert first is not None and second is not None
    assert first.id == second.id
    assert first.prompt_version == "v4-card"
    assert engine.calls == 1


def test_card_regenerates_on_new_revision(story):
    engine = FakeCardEngine(story[0].id, story[0].content)
    generator = _generator(engine)
    first = asyncio.run(generator.generate(0))
    assert first is not None
    db = SessionLocal()
    try:
        bump_revision(db)
        db.commit()
    finally:
        db.close()
    second = asyncio.run(generator.generate(1))
    assert second is not None
    assert second.id != first.id
    assert engine.calls == 2


def test_bad_card_uses_gently_fallback(story):
    generator = _generator(BadCardEngine())
    card = asyncio.run(generator.ensure_current())
    assert card is not None
    assert "要不要从这天聊起" in card.observation
    assert card.evidence_json


def test_bad_card_fallback_uses_changed_entry_not_global_latest(story, db):
    for entry in story:
        entry.updated_at = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
    revision = bump_revision(db)
    db.add(
        RecentCard(
            diary_revision=revision,
            observation="上一张卡",
            suggestions_json=[],
            evidence_json=[],
            range_json={
                "start": "2026-11-25",
                "end": "2026-11-25",
                "label": "上一张",
                "role": "primary",
            },
            created_at=datetime(2026, 12, 10, 12, tzinfo=timezone.utc),
        )
    )
    db.commit()

    old = story[0]
    old.updated_at = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    revision = bump_revision(db)
    db.commit()

    card = asyncio.run(_generator(BadCardEngine()).generate(revision))

    assert card is not None
    assert card.range_json["start"] == card.range_json["end"] == "2026-06-01"
    assert card.evidence_json[0]["entry_id"] == old.id
    assert card.evidence_json[0]["entry_date"] == "2026-06-01"
    assert "6 月 1 日" in card.observation


def test_recent_card_endpoint_returns_current_card(client, story):
    first = client.get("/api/recent-card")
    assert first.status_code == 200
    assert first.json()["diary_revision"] == 0
    for _ in range(40):
        data = client.get("/api/recent-card").json()
        if data["card"] is not None and data["status"] == "ready":
            assert data["card"]["observation"]
            assert data["card"]["evidence"]
            return
        import time

        time.sleep(0.05)
    raise AssertionError(data)


def test_empty_diary_does_not_report_generating(client, monkeypatch):
    from app.api import recent_card as recent_card_api

    calls = []
    monkeypatch.setattr(recent_card_api, "refresh_recent_card", calls.append)

    data = client.get("/api/recent-card").json()

    assert data == {"card": None, "status": "ready", "diary_revision": 0}
    assert calls == []


def test_deleting_last_entry_removes_its_card(client, db):
    from datetime import date

    from app.core.hash import hash_content
    from app.models import Entry, RecentCard
    from app.services.diary import bump_revision

    entry = Entry(
        entry_date=date(2026, 12, 14),
        content="这是唯一的一篇日记，删掉后就没有最近卡了。",
        content_hash=hash_content("这是唯一的一篇日记，删掉后就没有最近卡了。"),
    )
    db.add(entry)
    db.flush()
    revision = bump_revision(db)
    db.add(
        RecentCard(
            diary_revision=revision,
            observation="这来自已经被删除的日记。",
            suggestions_json=[],
            evidence_json=[
                {
                    "entry_id": entry.id,
                    "entry_date": "2026-12-14",
                    "quote": entry.content,
                    "content_hash": entry.content_hash,
                }
            ],
            range_json={
                "start": "2026-12-14",
                "end": "2026-12-14",
                "label": "最近更新",
                "role": "primary",
            },
            status="ready",
        )
    )
    db.commit()

    assert client.delete(f"/api/entries/{entry.id}").status_code == 204
    data = client.get("/api/recent-card").json()
    assert data["card"] is None
    assert data["status"] == "ready"
    exported = client.get("/api/export", params={"format": "json"}).json()
    assert exported["entries"] == []
    assert exported["recent_cards"] == []


def test_editing_an_old_entry_outside_latest_40_is_the_change(db):
    from datetime import date, datetime, timedelta, timezone

    from app.core.hash import hash_content
    from app.models import Entry, RecentCard

    old_content = "最旧的一篇，之前没有出现在最近四十篇里。"
    entries = []
    for index in range(41):
        text = f"第 {index} 篇测试日记，记录一件小事。"
        entry = Entry(
            entry_date=date(2026, 1, 1) + timedelta(days=index),
            content=text,
            content_hash=hash_content(text),
            updated_at=datetime(2026, 12, 9, 12, tzinfo=timezone.utc),
        )
        db.add(entry)
        entries.append(entry)
    db.commit()
    oldest = entries[0]
    revision = bump_revision(db)
    db.add(
        RecentCard(
            diary_revision=revision,
            observation="上一张卡",
            suggestions_json=[],
            evidence_json=[],
            range_json={
                "start": "2026-06-01",
                "end": "2026-06-01",
                "label": "上一张",
                "role": "primary",
            },
            created_at=datetime(2026, 12, 10, 12, tzinfo=timezone.utc),
        )
    )
    db.commit()

    oldest.content = old_content
    oldest.content_hash = hash_content(old_content)
    oldest.updated_at = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    revision = bump_revision(db)
    db.commit()

    engine = FakeCardEngine(oldest.id, old_content)
    card = asyncio.run(_generator(engine).generate(revision))

    assert card is not None
    assert card.range_json["start"] == card.range_json["end"] == oldest.entry_date.isoformat()
    assert card.evidence_json[0]["entry_id"] == oldest.id
    assert card.observation == "这两周你一直在往前推，虽然语气有点紧。"
    assert engine.calls == 1
