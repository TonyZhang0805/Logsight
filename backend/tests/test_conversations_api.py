from __future__ import annotations

import json
import time

import pytest
from sqlalchemy import func, select

from app.api import conversations as conversations_api
from app.api.conversations import get_chat_engine
from app.chat.schemas import (
    ChatAction,
    ChatEvidenceDraft,
    TimeResolutionDraft,
)
from app.core.hash import hash_content
from app.main import app
from app.models import Conversation, Message, RecentCard
from app.telemetry import empty_usage


class FakeChatEngine:
    """Deterministic chat engine: cites one real June quote without live calls."""

    engine_mode = "mock"

    def __init__(self, entry_id: str, quote: str, answer: str | None = None) -> None:
        self.entry_id = entry_id
        self.quote = quote
        self.answer = answer or (
            "我翻了你六月的日记。六月一日那天你去社区花园参加了第一次志愿者例会，"
            "还帮忙整理了工具间。要不要从那天聊起？"
        )
        self.usage = empty_usage()
        self.calls = 0
        self.card_ranges = []

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        self.card_ranges.append(card_range)
        ranges = [card_range] if card_range is not None else []
        return TimeResolutionDraft(ranges=ranges, question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        self.usage["tokens_in"] += 100
        self.usage["tokens_out"] += 25
        return ChatAction(
            action="answer",
            answer_type="recall",
            answer=self.answer,
            evidence=[ChatEvidenceDraft(entry_id=self.entry_id, quote=self.quote)],
        )


@pytest.fixture()
def fake_engine_override(story):
    june = next(entry for entry in story if entry.entry_date.month == 6)
    engine = FakeChatEngine(june.id, "社区花园今天开了第一次志愿者例会。")
    app.dependency_overrides[get_chat_engine] = lambda: engine
    try:
        yield engine
    finally:
        app.dependency_overrides.pop(get_chat_engine, None)


def create_conversation(client) -> str:
    response = client.post("/api/conversations")
    assert response.status_code == 201
    return response.json()["conversation"]["id"]


def stream_message(
    client,
    conversation_id: str,
    content: str,
    allow_web: bool = False,
    source_card_id: str | None = None,
) -> str:
    payload = {"content": content, "allow_web": allow_web}
    if source_card_id is not None:
        payload["source_card_id"] = source_card_id
    with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/messages",
        json=payload,
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return "".join(response.iter_text())


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())
        if data_lines:
            events.append((name, json.loads("\n".join(data_lines))))
    return events


def wait_for_card(client, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    data = {}
    while time.monotonic() < deadline:
        data = client.get("/api/recent-card").json()
        if data["card"] is not None and data["status"] == "ready":
            return data["card"]
        time.sleep(0.05)
    raise AssertionError(data)


def test_create_list_get_delete_conversation(client):
    created = client.post("/api/conversations")
    assert created.status_code == 201
    payload = created.json()
    conversation = payload["conversation"]
    assert conversation["title"] == "新回忆"
    assert conversation["message_count"] == 0
    assert payload["recent_card"] is None
    cid = conversation["id"]

    listed = client.get("/api/conversations").json()["items"]
    assert listed[0]["id"] == cid
    assert listed[0]["message_count"] == 0
    assert listed[0]["last_message_preview"] is None

    detail = client.get(f"/api/conversations/{cid}")
    assert detail.status_code == 200
    assert detail.json()["conversation"]["id"] == cid
    assert detail.json()["messages"] == []
    assert detail.json()["recent_card"] is None

    assert client.delete(f"/api/conversations/{cid}").status_code == 204
    assert client.get(f"/api/conversations/{cid}").status_code == 404
    assert client.delete(f"/api/conversations/{cid}").status_code == 404
    assert client.get("/api/conversations").json()["items"] == []


def test_conversation_and_message_timestamps_include_the_utc_offset(client, story, fake_engine_override):
    cid = create_conversation(client)
    stream_message(client, cid, "六月我在干嘛？")

    detail = client.get(f"/api/conversations/{cid}").json()
    assert detail["conversation"]["created_at"].endswith("+00:00")
    assert detail["conversation"]["updated_at"].endswith("+00:00")
    assert all(message["created_at"].endswith("+00:00") for message in detail["messages"])

    listed = client.get("/api/conversations").json()["items"][0]
    assert listed["updated_at"].endswith("+00:00")


def test_two_conversations_share_the_current_card(client, story, db):
    card = wait_for_card(client)
    first = client.post("/api/conversations").json()
    second = client.post("/api/conversations").json()

    assert first["recent_card"]["id"] == second["recent_card"]["id"] == card["id"]
    detail = client.get(f"/api/conversations/{first['conversation']['id']}").json()
    assert detail["recent_card"]["id"] == card["id"]
    assert all(message["role"] != "card" for message in detail["messages"])
    assert db.scalar(select(func.count()).select_from(RecentCard)) == 1


def test_message_sse_returns_evidence_and_done(client, story, fake_engine_override):
    cid = create_conversation(client)

    body = stream_message(client, cid, "六月我在干嘛？")

    assert "event: evidence" in body
    assert "event: done" in body
    events = parse_sse(body)
    names = [name for name, _ in events]
    assert names[0] == "status"
    assert "ranges" in names
    assert "token" in names
    assert names[-1] == "done"

    statuses = [data["stage"] for name, data in events if name == "status"]
    assert statuses[0] == "resolving"
    assert "reading" in statuses
    assert "writing" in statuses

    ranges = next(data for name, data in events if name == "ranges")["ranges"]
    assert ranges[0]["start"] == "2026-06-01"
    assert ranges[0]["end"] == "2026-06-30"

    tokens = "".join(data["text"] for name, data in events if name == "token")
    assert tokens == fake_engine_override.answer
    evidence = next(data for name, data in events if name == "evidence")["items"]
    assert evidence[0]["entry_id"] == fake_engine_override.entry_id
    assert next(data for name, data in events if name == "web_sources")["items"] == []
    done = next(data for name, data in events if name == "done")
    assert done["conversation_id"] == cid
    assert done["title"] == "六月我在干嘛？"


def test_message_persists_title_counts_and_preview(client, story, db, fake_engine_override):
    cid = create_conversation(client)

    stream_message(client, cid, "六月我在干嘛？")

    detail = client.get(f"/api/conversations/{cid}").json()
    assert detail["conversation"]["title"] == "六月我在干嘛？"
    assert detail["conversation"]["message_count"] == 2
    row = db.get(Conversation, cid)
    db.refresh(row)
    assert row.last_message_at is not None
    assert row.updated_at >= row.created_at
    assert [message["role"] for message in detail["messages"]] == ["user", "assistant"]
    assistant = detail["messages"][1]
    assert assistant["status"] == "complete"
    assert assistant["answer_type"] == "recall"
    assert assistant["evidence"][0]["entry_id"] == fake_engine_override.entry_id
    assert assistant["evidence"][0]["entry_exists"] is True
    assert assistant["evidence"][0]["entry_changed"] is False
    assert assistant["used_ranges"][0]["start"] == "2026-06-01"
    assert assistant["web_sources"] == []
    assert assistant["web_searches"] == []
    assert detail["messages"][0]["web_searches"] is None
    assert set(assistant) == {
        "id",
        "role",
        "content",
        "status",
        "answer_type",
        "evidence",
        "used_ranges",
        "web_sources",
        "web_searches",
        "created_at",
    }

    listed = client.get("/api/conversations").json()["items"]
    assert listed[0]["id"] == cid
    assert listed[0]["message_count"] == 2
    assert listed[0]["last_message_preview"].startswith("我翻了你六月的日记")


def test_message_source_card_id_reaches_time_resolver(client, db, fake_engine_override):
    card = RecentCard(
        diary_revision=1,
        observation="你最近有点累。",
        suggestions_json=["能陪我聊聊那阵子吗？"],
        evidence_json=[],
        range_json={
            "start": "2026-06-01",
            "end": "2026-06-30",
            "label": "最近更新",
            "role": "primary",
        },
    )
    db.add(card)
    db.commit()
    db.refresh(card)
    cid = create_conversation(client)

    body = stream_message(
        client,
        cid,
        "能陪我聊聊那阵子吗？",
        source_card_id=card.id,
    )

    assert "event: done" in body
    hint = fake_engine_override.card_ranges[-1]
    assert hint is not None
    assert (hint.start.isoformat(), hint.end.isoformat()) == ("2026-06-01", "2026-06-30")


def test_detail_enriches_edited_and_deleted_evidence(client, story, db, fake_engine_override):
    cid = create_conversation(client)
    june = next(entry for entry in story if entry.entry_date.month == 6)
    stream_message(client, cid, "六月我在干嘛？")

    june.content = "这篇日记后来被改过了，只剩这一句。"
    june.content_hash = hash_content(june.content)
    db.commit()

    detail = client.get(f"/api/conversations/{cid}").json()
    evidence = detail["messages"][1]["evidence"][0]
    assert evidence["entry_exists"] is True
    assert evidence["entry_changed"] is True
    assert evidence["quote"] == "社区花园今天开了第一次志愿者例会。"
    assert detail["messages"][1]["content"]

    db.delete(june)
    db.commit()

    detail = client.get(f"/api/conversations/{cid}").json()
    evidence = detail["messages"][1]["evidence"][0]
    assert evidence["entry_exists"] is False
    assert evidence["quote"] == "社区花园今天开了第一次志愿者例会。"


def test_delete_conversation_cascades_messages(client, story, db, fake_engine_override):
    cid = create_conversation(client)
    stream_message(client, cid, "六月我在干嘛？")
    assert db.scalar(select(func.count()).select_from(Message)) == 2

    assert client.delete(f"/api/conversations/{cid}").status_code == 204

    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Conversation)) == 0
    assert db.scalar(select(func.count()).select_from(Message)) == 0


def test_message_rejects_unknown_conversation(client):
    response = client.post(
        "/api/conversations/missing/messages",
        json={"content": "六月我在干嘛？", "allow_web": False},
    )
    assert response.status_code == 404


def test_message_rejects_blank_content(client):
    cid = create_conversation(client)
    response = client.post(
        f"/api/conversations/{cid}/messages",
        json={"content": "   ", "allow_web": False},
    )
    assert response.status_code == 422


def test_same_conversation_returns_409_while_active(client):
    cid = create_conversation(client)
    conversations_api.ACTIVE.add(cid)
    try:
        response = client.post(
            f"/api/conversations/{cid}/messages",
            json={"content": "六月我在干嘛？", "allow_web": False},
        )
    finally:
        conversations_api.ACTIVE.discard(cid)

    assert response.status_code == 409
    assert "正在回答中" in response.json()["detail"]


def test_unknown_evidence_rows_are_skipped_on_read(client, story, db, fake_engine_override):
    cid = create_conversation(client)
    stream_message(client, cid, "六月我在干嘛？")
    assistant = db.scalar(select(Message).where(Message.role == "assistant"))
    assistant.evidence_json = [{"quote": "没有 entry id 的坏数据"}, {"entry_id": "ghost"}]
    db.commit()

    detail = client.get(f"/api/conversations/{cid}").json()
    assert detail["messages"][1]["evidence"] == []


def test_entries_can_be_deleted_and_conversation_detail_still_loads(client, story):
    cid = create_conversation(client)
    entry_id = story[0].id
    assert client.delete(f"/api/entries/{entry_id}").status_code == 204

    detail = client.get(f"/api/conversations/{cid}")
    assert detail.status_code == 200
    assert detail.json()["messages"] == []
    assert isinstance(detail.json()["recent_card"], dict | None)
