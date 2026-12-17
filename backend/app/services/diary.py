from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import DiaryMeta, Entry, utcnow

HK = ZoneInfo("Asia/Hong_Kong")


def today_hk() -> date:
    return datetime.now(HK).date()


@dataclass(frozen=True)
class DiaryCoverage:
    first_date: date | None
    last_date: date | None
    count: int
    month_counts: dict[str, int]

    def prompt_text(self) -> str:
        if self.count == 0 or self.first_date is None or self.last_date is None:
            return "日记还没有内容。"
        months = "、".join(
            f"{month} {count} 篇" for month, count in sorted(self.month_counts.items())
        )
        return (
            f"日记覆盖：{self.first_date.isoformat()} 至 {self.last_date.isoformat()}，"
            f"共 {self.count} 篇；按月：{months}。"
        )


def get_or_create_meta(db: Session) -> DiaryMeta:
    meta = db.get(DiaryMeta, 1)
    if meta is not None:
        return meta
    now = utcnow()
    db.execute(
        sqlite_insert(DiaryMeta)
        .values(id=1, revision=0, updated_at=now)
        .on_conflict_do_nothing(index_elements=[DiaryMeta.id])
    )
    meta = db.get(DiaryMeta, 1, populate_existing=True)
    if meta is None:
        raise RuntimeError("diary_meta singleton could not be created")
    return meta


def get_revision(db: Session) -> int:
    meta = db.get(DiaryMeta, 1)
    return meta.revision if meta is not None else 0


def bump_revision(db: Session) -> int:
    now = utcnow()
    db.execute(
        sqlite_insert(DiaryMeta)
        .values(id=1, revision=1, updated_at=now)
        .on_conflict_do_update(
            index_elements=[DiaryMeta.id],
            set_={"revision": DiaryMeta.revision + 1, "updated_at": now},
        )
    )
    meta = db.get(DiaryMeta, 1, populate_existing=True)
    if meta is None:
        raise RuntimeError("diary_meta singleton missing after revision bump")
    return meta.revision


def get_coverage(db: Session) -> DiaryCoverage:
    days = list(db.scalars(select(Entry.entry_date).order_by(Entry.entry_date)).all())
    month_counts = Counter(day.strftime("%Y-%m") for day in days)
    return DiaryCoverage(
        first_date=days[0] if days else None,
        last_date=days[-1] if days else None,
        count=len(days),
        month_counts=dict(sorted(month_counts.items())),
    )


def recent_entries(db: Session, days: int = 30, now: datetime | None = None) -> list[Entry]:
    cutoff = (now or utcnow()).date() - timedelta(days=days)
    stmt = select(Entry).where(Entry.entry_date >= cutoff).order_by(Entry.entry_date)
    return list(db.scalars(stmt).all())


def nearest_available_date(db: Session, today: date | None = None) -> date:
    """Today if it has no entry, otherwise the closest earlier free day."""
    day = today or today_hk()
    occupied = set(db.scalars(select(Entry.entry_date).where(Entry.entry_date <= day)).all())
    while day in occupied:
        day -= timedelta(days=1)
    return day
