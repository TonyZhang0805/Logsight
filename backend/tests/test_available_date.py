from datetime import date, datetime, timedelta

from app.core.hash import hash_content
from app.models import Entry
from app.services.diary import HK, nearest_available_date


def _entry(day: date) -> Entry:
    text = f"{day.isoformat()} 的临时日记。"
    return Entry(entry_date=day, content=text, content_hash=hash_content(text))


def test_available_date_defaults_to_today_when_today_is_free(db):
    today = date(2026, 12, 17)

    assert nearest_available_date(db, today) == today


def test_available_date_finds_the_nearest_earlier_free_day(db):
    today = date(2026, 12, 17)
    for day in (today, today - timedelta(days=1), today - timedelta(days=3)):
        db.add(_entry(day))
    db.commit()

    assert nearest_available_date(db, today) == today - timedelta(days=2)


def test_available_date_keeps_scanning_across_a_full_run(db):
    today = date(2026, 12, 17)
    for offset in range(4):
        db.add(_entry(today - timedelta(days=offset)))
    db.commit()

    assert nearest_available_date(db, today) == today - timedelta(days=4)


def test_available_date_endpoint_is_routable_and_uncached(client, db):
    before = nearest_available_date(db)
    response = client.get("/api/entries/available-date")

    assert response.status_code == 200
    assert response.json() == {"date": before.isoformat()}
    assert response.headers["cache-control"] == "no-store"

    db.add(_entry(before))
    db.commit()
    after = client.get("/api/entries/available-date").json()["date"]
    assert after == (before - timedelta(days=1)).isoformat()
    assert before == datetime.now(HK).date()
