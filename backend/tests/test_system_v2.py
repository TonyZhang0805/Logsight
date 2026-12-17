from __future__ import annotations

from app.api import system as system_api
from app.core.config import Settings


def _settings(**overrides) -> Settings:
    values = {"_env_file": None}
    values.update(overrides)
    return Settings(**values)


def test_meta_reports_v2_shape_and_limits(client):
    data = client.get("/api/meta").json()

    assert set(data) == {"mode", "model", "web_search_enabled", "diary", "limits"}
    assert data["mode"] == "mock"
    assert data["model"]
    assert isinstance(data["web_search_enabled"], bool)
    assert data["diary"] == {"first_date": None, "last_date": None, "count": 0}
    assert data["limits"] == {"max_message_chars": 4000, "max_tool_calls": 4}
    assert "dimensions" not in data
    assert "pipeline_version" not in data
    assert "prompt_version" not in data


def test_meta_reports_diary_coverage(client, story):
    data = client.get("/api/meta").json()

    assert data["diary"] == {
        "first_date": "2026-06-01",
        "last_date": "2026-11-25",
        "count": len(story),
    }


def test_meta_web_search_flag_follows_provider_config(client, monkeypatch):
    monkeypatch.setattr(
        system_api, "get_settings", lambda: _settings(zhipu_api_key=None)
    )
    assert client.get("/api/meta").json()["web_search_enabled"] is False

    monkeypatch.setattr(
        system_api, "get_settings", lambda: _settings(zhipu_api_key="fake.key")
    )
    assert client.get("/api/meta").json()["web_search_enabled"] is True

    monkeypatch.setattr(
        system_api,
        "get_settings",
        lambda: _settings(zhipu_api_key="fake.key", web_search_provider="none"),
    )
    assert client.get("/api/meta").json()["web_search_enabled"] is False


def test_meta_mode_follows_effective_engine(client, monkeypatch):
    monkeypatch.setattr(
        system_api,
        "get_settings",
        lambda: _settings(llm_mode="deepseek", deepseek_api_key="fake.key"),
    )
    assert client.get("/api/meta").json()["mode"] == "deepseek"

    monkeypatch.setattr(
        system_api,
        "get_settings",
        lambda: _settings(llm_mode="deepseek", deepseek_api_key=None),
    )
    assert client.get("/api/meta").json()["mode"] == "mock"


def test_export_includes_conversations_messages_and_cards(client, db):
    from app.models import Conversation, Message, RecentCard

    conversation = Conversation(title="六月")
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    db.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content="六月我在干嘛？",
        )
    )
    db.add(
        RecentCard(
            diary_revision=0,
            observation="最近在推进项目。",
            suggestions_json=["聊聊吗？"],
            evidence_json=[],
            range_json={},
        )
    )
    db.commit()

    data = client.get("/api/export", params={"format": "json"}).json()
    assert data["conversations"][0]["id"] == conversation.id
    assert data["messages"][0]["content"] == "六月我在干嘛？"
    assert data["messages"][0]["web_searches"] is None
    assert data["recent_cards"][0]["observation"] == "最近在推进项目。"
    assert "reviews" not in data


def test_delete_all_wipes_v2_tables(client, db):
    from app.models import Conversation, Message

    conversation = Conversation(title="t")
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    db.add(Message(conversation_id=conversation.id, role="user", content="hi"))
    db.commit()

    assert client.delete("/api/data").status_code == 204
    assert client.get("/api/conversations").json()["items"] == []
