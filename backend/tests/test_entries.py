from app.core.hash import hash_content


def test_create_search_edit_delete(client):
    response = client.post(
        "/api/entries",
        json={"entry_date": "2026-06-01", "content": "hello world"},
    )
    assert response.status_code == 201
    entry = response.json()
    assert entry["content_hash"] == hash_content("hello world")

    duplicate = client.post(
        "/api/entries",
        json={"entry_date": "2026-06-01", "content": "another"},
    )
    assert duplicate.status_code == 409

    search = client.get("/api/entries", params={"q": "hello"})
    assert search.status_code == 200
    assert [item["id"] for item in search.json()] == [entry["id"]]

    updated = client.patch(f"/api/entries/{entry['id']}", json={"content": "hello again"})
    assert updated.status_code == 200
    assert updated.json()["content_hash"] != entry["content_hash"]

    ranged = client.get("/api/entries", params={"from": "2026-06-01", "to": "2026-06-02"})
    assert len(ranged.json()) == 1

    deleted = client.delete(f"/api/entries/{entry['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/entries").json() == []


def test_entries_page_returns_all_with_total(client):
    from datetime import date, timedelta

    start = date(2026, 1, 1)
    for index in range(25):
        day = (start + timedelta(days=index)).isoformat()
        response = client.post(
            "/api/entries",
            json={"entry_date": day, "content": f"第 {index} 篇日记，contains needle"},
        )
        assert response.status_code == 201

    first = client.get("/api/entries/page", params={"page": 1, "page_size": 10})
    assert first.status_code == 200
    body = first.json()
    assert body["total"] == 25
    assert body["page"] == 1
    assert body["page_size"] == 10
    assert len(body["items"]) == 10
    assert body["items"][0]["entry_date"] == "2026-01-25"
    assert body["items"][-1]["entry_date"] == "2026-01-16"

    third = client.get("/api/entries/page", params={"page": 3, "page_size": 10}).json()
    assert len(third["items"]) == 5
    assert third["items"][-1]["entry_date"] == "2026-01-01"

    beyond = client.get("/api/entries/page", params={"page": 4, "page_size": 10}).json()
    assert beyond["items"] == []
    assert beyond["total"] == 25

    searched = client.get(
        "/api/entries/page", params={"page": 1, "page_size": 10, "q": "needle"}
    ).json()
    assert searched["total"] == 25

    too_large = client.get("/api/entries/page", params={"page_size": 11})
    assert too_large.status_code == 422
    bad_page = client.get("/api/entries/page", params={"page": 0})
    assert bad_page.status_code == 422


def test_future_entry_date_is_rejected(client):
    response = client.post(
        "/api/entries",
        json={"entry_date": "2099-01-01", "content": "这是一篇未来日记。"},
    )

    assert response.status_code == 422
    assert "未来" in response.json()["detail"]
    assert client.get("/api/entries").json() == []


def test_search_date_filter_is_applied_before_the_fts_limit(client, db):
    from datetime import date, timedelta

    from app.models import Entry

    base = date(2026, 1, 1)
    for index in range(120):
        content = f"第 {index} 篇：needle 高频词。"
        db.add(
            Entry(
                entry_date=base + timedelta(days=index),
                content=content,
                content_hash=hash_content(content),
            )
        )
    june_content = "六月的唯一 needle 记录。"
    db.add(
        Entry(
            entry_date=date(2026, 6, 1),
            content=june_content,
            content_hash=hash_content(june_content),
        )
    )
    db.commit()

    found = client.get(
        "/api/entries",
        params={"q": "needle", "from": "2026-06-01", "to": "2026-06-30"},
    ).json()

    assert [item["entry_date"] for item in found] == ["2026-06-01"]
