from fastapi.testclient import TestClient

from app.main import app


def create_entry(client, content: str = "原始日记内容。", date: str = "2026-12-14"):
    response = client.post("/api/entries", json={"entry_date": date, "content": content})
    assert response.status_code == 201
    return response.json()


def test_entry_draft_starts_empty(client):
    entry = create_entry(client)

    response = client.get(f"/api/entries/{entry['id']}/draft")

    assert response.status_code == 200
    assert response.json() is None


def test_entry_draft_roundtrip_keeps_the_original_entry_untouched(client):
    entry = create_entry(client)
    content = "这一段改了一半，还没有保存。"

    saved = client.put(
        f"/api/entries/{entry['id']}/draft",
        json={"content": content, "base_content_hash": entry["content_hash"]},
    )

    assert saved.status_code == 200
    body = saved.json()
    assert body["content"] == content
    assert body["updated_at"]

    fetched = client.get(f"/api/entries/{entry['id']}/draft")
    assert fetched.json() == body
    assert client.get(f"/api/entries/{entry['id']}").json()["content"] == "原始日记内容。"


def test_entry_draft_keeps_blank_content(client):
    entry = create_entry(client)

    saved = client.put(
        f"/api/entries/{entry['id']}/draft",
        json={"content": "", "base_content_hash": entry["content_hash"]},
    )

    assert saved.status_code == 200
    assert saved.json()["content"] == ""
    assert client.get(f"/api/entries/{entry['id']}/draft").json()["content"] == ""
    assert client.get(f"/api/entries/{entry['id']}").json()["content"] == "原始日记内容。"


def test_entry_draft_matching_its_entry_is_cleared(client):
    entry = create_entry(client)
    client.put(
        f"/api/entries/{entry['id']}/draft",
        json={"content": "改了一下", "base_content_hash": entry["content_hash"]},
    )

    cleared = client.put(
        f"/api/entries/{entry['id']}/draft",
        json={
            "content": entry["content"],
            "base_content_hash": entry["content_hash"],
        },
    )

    assert cleared.status_code == 200
    assert cleared.json() is None
    assert client.get(f"/api/entries/{entry['id']}/draft").json() is None


def test_patch_entry_clears_its_draft(client):
    entry = create_entry(client)
    client.put(
        f"/api/entries/{entry['id']}/draft",
        json={"content": "改了一半", "base_content_hash": entry["content_hash"]},
    )

    updated = client.patch(f"/api/entries/{entry['id']}", json={"content": "保存后的新内容"})

    assert updated.status_code == 200
    assert client.get(f"/api/entries/{entry['id']}/draft").json() is None


def test_delete_entry_clears_its_draft(client):
    entry = create_entry(client)
    client.put(f"/api/entries/{entry['id']}/draft", json={"content": "改了一半"})

    assert client.delete(f"/api/entries/{entry['id']}").status_code == 204

    assert client.get(f"/api/entries/{entry['id']}/draft").status_code == 404


def test_stale_entry_draft_is_rejected_after_entry_changes(client):
    entry = create_entry(client, content="第一版")
    old_hash = entry["content_hash"]
    client.patch(f"/api/entries/{entry['id']}", json={"content": "第二版"})

    stale = client.put(
        f"/api/entries/{entry['id']}/draft",
        json={"content": "第一版的迟到草稿", "base_content_hash": old_hash},
    )

    assert stale.status_code == 409
    assert client.get(f"/api/entries/{entry['id']}/draft").json() is None


def test_entry_draft_survives_app_restart(client):
    entry = create_entry(client)
    client.put(
        f"/api/entries/{entry['id']}/draft",
        json={"content": "重启后接着写", "base_content_hash": entry["content_hash"]},
    )

    with TestClient(app) as restarted:
        restored = restarted.get(f"/api/entries/{entry['id']}/draft")

    assert restored.status_code == 200
    assert restored.json()["content"] == "重启后接着写"


def test_delete_entry_draft_endpoint(client):
    entry = create_entry(client)
    client.put(f"/api/entries/{entry['id']}/draft", json={"content": "改了一半"})

    assert client.delete(f"/api/entries/{entry['id']}/draft").status_code == 204
    assert client.get(f"/api/entries/{entry['id']}/draft").json() is None


def test_entry_draft_rejects_too_long_content(client):
    entry = create_entry(client)

    response = client.put(
        f"/api/entries/{entry['id']}/draft",
        json={"content": "字" * 5001, "base_content_hash": entry["content_hash"]},
    )

    assert response.status_code == 422


def test_entry_draft_missing_entry_returns_404(client):
    assert client.get("/api/entries/missing/draft").status_code == 404
    assert client.put("/api/entries/missing/draft", json={"content": "x"}).status_code == 404
    assert client.delete("/api/entries/missing/draft").status_code == 404
