from fastapi.testclient import TestClient

from app.main import app


def test_draft_starts_empty(client):
    response = client.get("/api/draft")

    assert response.status_code == 200
    assert response.json() is None
    assert client.get("/api/entries").json() == []


def test_draft_roundtrip_does_not_create_diary_entry(client):
    saved = client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": "今天写到一半，去看了一眼窗外。"},
    )

    assert saved.status_code == 200
    body = saved.json()
    assert body["entry_date"] == "2026-12-09"
    assert body["content"] == "今天写到一半，去看了一眼窗外。"
    assert body["updated_at"]

    fetched = client.get("/api/draft")
    assert fetched.status_code == 200
    assert fetched.json() == body

    # A draft is not a saved diary entry.
    assert client.get("/api/entries").json() == []


def test_draft_updates_content_and_date(client):
    client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": "第一版"},
    )
    updated = client.put(
        "/api/draft",
        json={"entry_date": "2026-12-08", "content": "第二版，换了日期。"},
    )

    assert updated.status_code == 200
    assert updated.json()["entry_date"] == "2026-12-08"
    assert updated.json()["content"] == "第二版，换了日期。"
    assert client.get("/api/draft").json()["content"] == "第二版，换了日期。"


def test_blank_draft_clears_it(client):
    client.put("/api/draft", json={"entry_date": "2026-12-09", "content": "先写一点"})

    cleared = client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": "   \n  "},
    )

    assert cleared.status_code == 200
    assert cleared.json() is None
    assert client.get("/api/draft").json() is None


def test_delete_draft(client):
    client.put("/api/draft", json={"entry_date": "2026-12-09", "content": "先写一点"})

    deleted = client.delete("/api/draft")

    assert deleted.status_code == 204
    assert client.get("/api/draft").json() is None


def test_draft_survives_app_restart(client):
    client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": "重启以后还要在。"},
    )

    with TestClient(app) as restarted:
        restored = restarted.get("/api/draft")

    assert restored.status_code == 200
    assert restored.json()["content"] == "重启以后还要在。"
    assert restored.json()["entry_date"] == "2026-12-09"


def test_saving_entry_clears_draft(client):
    client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": "写完了，准备保存。"},
    )

    created = client.post(
        "/api/entries",
        json={"entry_date": "2026-12-09", "content": "写完了，准备保存。"},
    )

    assert created.status_code == 201
    assert client.get("/api/draft").json() is None


def test_draft_rejects_too_long_content(client):
    response = client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": "字" * 5001},
    )

    assert response.status_code == 422


def test_get_draft_drops_stale_copy_after_entry_was_saved(client):
    content = "已经写进日记的内容。"
    created = client.post(
        "/api/entries",
        json={"entry_date": "2026-12-09", "content": content},
    )
    assert created.status_code == 201

    # Simulate an autosave that was already in flight when the entry cleared
    # the draft, landing just afterwards. A date that now has an entry cannot
    # accept a draft, even when the stale text matches the saved entry.
    stale = client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": content},
    )
    assert stale.status_code == 409

    assert client.get("/api/draft").json() is None


def test_late_draft_with_different_text_cannot_resurrect_after_save(client, db):
    from datetime import date

    from app.models import Draft

    created = client.post(
        "/api/entries",
        json={"entry_date": "2026-12-09", "content": "最终保存的新全文。"},
    )
    assert created.status_code == 201

    stale = client.put(
        "/api/draft",
        json={"entry_date": "2026-12-09", "content": "更早的旧草稿内容。"},
    )
    assert stale.status_code == 409
    assert client.get("/api/draft").json() is None

    # A draft left behind by an older build is cleared on read once its date
    # already has a saved entry, regardless of whether the text still matches.
    db.add(Draft(id=1, entry_date=date(2026, 12, 9), content="以前留下的旧草稿。"))
    db.commit()
    assert client.get("/api/draft").json() is None


def test_future_draft_date_is_rejected(client):
    response = client.put(
        "/api/draft",
        json={"entry_date": "2099-01-01", "content": "未来的草稿。"},
    )

    assert response.status_code == 422
    assert "未来" in response.json()["detail"]
    assert client.get("/api/draft").json() is None
