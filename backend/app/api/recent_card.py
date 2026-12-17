from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cards.generator import has_entries, refresh_recent_card, serialize_card
from app.core.db import get_db
from app.models import RecentCard
from app.services.diary import get_revision

router = APIRouter(prefix="/api/recent-card", tags=["recent-card"])


@router.get("")
def get_recent_card(background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    revision = get_revision(db)
    latest = db.scalar(select(RecentCard).order_by(RecentCard.diary_revision.desc()).limit(1))
    if not has_entries(db):
        return {"card": None, "status": "ready", "diary_revision": revision}
    status = "ready"
    if latest is None or latest.diary_revision < revision:
        status = "generating"
        background_tasks.add_task(refresh_recent_card, revision)
    return {
        "card": serialize_card(db, latest) if latest is not None else None,
        "status": status,
        "diary_revision": revision,
    }
