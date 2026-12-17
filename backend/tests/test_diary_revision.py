from datetime import date, datetime, timezone

from sqlalchemy import func, select

from app.core.hash import hash_content
from app.models import DiaryMeta, Entry
from app.services.diary import (
    DiaryCoverage,
    bump_revision,
    get_coverage,
    get_or_create_meta,
    get_revision,
    recent_entries,
)


def _add_entry(db, day: str, content: str) -> Entry:
    entry = Entry(
        entry_date=date.fromisoformat(day),
        content=content,
        content_hash=hash_content(content),
    )
    db.add(entry)
    return entry


def test_create_update_delete_bump_revision(client, db):
    first = client.post(
        "/api/entries",
        json={"entry_date": "2026-06-01", "content": "今天开始实习。"},
    ).json()
    db.expire_all()
    assert get_revision(db) == 1
    assert (
        client.patch(
            f"/api/entries/{first['id']}",
            json={"content": "今天开始实习，很紧张。"},
        ).status_code
        == 200
    )
    db.expire_all()
    assert get_revision(db) == 2
    assert client.delete(f"/api/entries/{first['id']}").status_code == 204
    db.expire_all()
    assert get_revision(db) == 3


def test_failed_duplicate_does_not_bump(client, db):
    payload = {"entry_date": "2026-06-01", "content": "a"}
    assert client.post("/api/entries", json=payload).status_code == 201
    assert client.post("/api/entries", json=payload).status_code == 409
    db.expire_all()
    assert get_revision(db) == 1


def test_missing_update_and_delete_do_not_bump(client, db):
    assert client.patch("/api/entries/missing", json={"content": "x"}).status_code == 404
    assert client.delete("/api/entries/missing").status_code == 404
    db.expire_all()
    assert get_revision(db) == 0


def test_get_revision_is_read_only(db):
    assert get_revision(db) == 0
    assert db.get(DiaryMeta, 1) is None


def test_get_or_create_meta_is_singleton(db):
    meta = get_or_create_meta(db)
    db.commit()
    assert meta.id == 1
    assert meta.revision == 0
    again = get_or_create_meta(db)
    assert again.id == 1
    assert db.scalar(select(func.count()).select_from(DiaryMeta)) == 1


def test_bump_revision_persists_and_increments(db):
    assert bump_revision(db) == 1
    db.commit()
    db.expire_all()
    assert get_revision(db) == 1
    assert bump_revision(db) == 2
    db.commit()
    db.expire_all()
    assert get_revision(db) == 2
    assert db.get(DiaryMeta, 1).updated_at is not None


def test_coverage_empty_diary(db):
    coverage = get_coverage(db)
    assert coverage == DiaryCoverage(first_date=None, last_date=None, count=0, month_counts={})
    assert coverage.prompt_text() == "日记还没有内容。"


def test_coverage_counts_ordered_months(db):
    # inserted out of order on purpose: get_coverage must order by entry_date
    _add_entry(db, "2026-08-05", "c")
    _add_entry(db, "2026-06-01", "a")
    _add_entry(db, "2026-06-30", "b")
    db.commit()

    coverage = get_coverage(db)

    assert coverage.first_date == date(2026, 6, 1)
    assert coverage.last_date == date(2026, 8, 5)
    assert coverage.count == 3
    assert coverage.month_counts == {"2026-06": 2, "2026-08": 1}
    assert coverage.prompt_text() == (
        "日记覆盖：2026-06-01 至 2026-08-05，共 3 篇；"
        "按月：2026-06 2 篇、2026-08 1 篇。"
    )


def test_recent_entries_filters_by_days_and_orders_ascending(db):
    _add_entry(db, "2026-05-01", "old")
    _add_entry(db, "2026-06-10", "new")
    _add_entry(db, "2026-06-05", "middle")
    db.commit()

    now = datetime(2026, 6, 20, tzinfo=timezone.utc)

    recent = recent_entries(db, days=30, now=now)
    assert [entry.content for entry in recent] == ["middle", "new"]

    wider = recent_entries(db, days=60, now=now)
    assert [entry.content for entry in wider] == ["old", "middle", "new"]


def test_recent_entries_defaults_to_now(db):
    today = datetime.now(timezone.utc).date()
    entry = _add_entry(db, today.isoformat(), "today")
    db.commit()
    assert [item.id for item in recent_entries(db)] == [entry.id]
