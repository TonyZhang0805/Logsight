import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.db import SessionLocal, init_db
from app.models import Conversation, DiaryMeta, Message, RecentCard


def test_conversation_message_cascade(db):
    conv = Conversation(title="t")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    msg = Message(conversation_id=conv.id, role="user", content="hi")
    db.add(msg)
    db.commit()
    db.refresh(msg)
    db.delete(conv)
    db.commit()
    assert db.get(Message, msg.id) is None


def test_message_fk_cascades_on_raw_conversation_delete(db):
    conv = Conversation(title="t")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    msg = Message(conversation_id=conv.id, role="user", content="hi")
    db.add(msg)
    db.commit()
    db.refresh(msg)

    db.execute(text("DELETE FROM conversations WHERE id = :id"), {"id": conv.id})
    db.commit()
    fresh = SessionLocal()
    try:
        assert fresh.get(Message, msg.id) is None
    finally:
        fresh.close()


def test_conversation_and_message_defaults(db):
    conv = Conversation()
    db.add(conv)
    db.commit()
    db.refresh(conv)
    assert conv.title == "新回忆"
    assert conv.message_count == 0
    assert conv.last_message_at is None
    assert conv.created_at is not None
    assert conv.updated_at is not None

    msg = Message(conversation_id=conv.id, role="user", content="hi")
    db.add(msg)
    db.commit()
    db.refresh(msg)
    assert msg.status == "complete"
    assert msg.answer_type is None
    assert msg.evidence_json == []
    assert msg.used_ranges_json == []
    assert msg.web_sources_json == []
    assert msg.card_id is None
    assert msg.tool_calls == 0
    assert msg.prompt_tokens == 0
    assert msg.completion_tokens == 0
    assert msg.cost_usd == 0.0
    assert msg.error is None
    assert msg.created_at is not None


def test_diary_meta_defaults(db):
    meta = DiaryMeta()
    db.add(meta)
    db.commit()
    db.refresh(meta)
    assert meta.id == 1
    assert meta.revision == 0
    assert meta.generating_revision is None
    assert meta.updated_at is not None


def test_diary_meta_is_singleton(db):
    db.add(DiaryMeta(id=1))
    db.commit()
    with pytest.raises(IntegrityError):
        db.add(DiaryMeta(id=2))
        db.commit()
    db.rollback()


def test_diary_meta_singleton_and_card_revision_unique(db):
    db.add(DiaryMeta(id=1, revision=0))
    db.commit()
    db.add(
        RecentCard(
            diary_revision=1,
            observation="x",
            suggestions_json=[],
            evidence_json=[],
            range_json={},
        )
    )
    db.commit()
    with pytest.raises(IntegrityError):
        db.add(
            RecentCard(
                diary_revision=1,
                observation="y",
                suggestions_json=[],
                evidence_json=[],
                range_json={},
            )
        )
        db.commit()
    db.rollback()


def test_recent_card_defaults(db):
    card = RecentCard(
        diary_revision=1,
        observation="这两周你三次提到项目",
        suggestions_json=["最近项目怎么样？"],
        evidence_json=[],
        range_json={"start": "2026-11-23", "end": "2026-12-06", "label": "最近两周"},
    )
    db.add(card)
    db.commit()
    db.refresh(card)
    assert card.id
    assert card.status == "ready"
    assert card.model is None
    assert card.prompt_version is None
    assert card.created_at is not None


def test_init_db_adds_web_search_column_to_existing_messages(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE messages (id VARCHAR(36) PRIMARY KEY)"))

    init_db(bind=engine)

    columns = {column["name"] for column in inspect(engine).get_columns("messages")}
    assert "web_searches_json" in columns
