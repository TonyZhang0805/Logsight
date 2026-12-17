from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models import Draft, Entry, utcnow
from app.schemas import DraftRead, DraftUpsert
from app.services.diary import today_hk

router = APIRouter(prefix="/api/draft", tags=["draft"])

DRAFT_ID = 1


@router.get("", response_model=DraftRead | None)
def get_draft(db: Session = Depends(get_db)):
    draft = db.get(Draft, DRAFT_ID)
    if draft is None:
        return None
    # An autosave may land just after the entry was saved and clear the draft.
    # A date that now has a saved entry can no longer hold a new-diary draft,
    # even if the stale text no longer matches the final entry content.
    saved = db.scalar(select(Entry.id).where(Entry.entry_date == draft.entry_date))
    if saved is not None:
        db.delete(draft)
        db.commit()
        return None
    return DraftRead.model_validate(draft)


@router.put("", response_model=DraftRead | None)
def save_draft(payload: DraftUpsert, db: Session = Depends(get_db)):
    if payload.entry_date > today_hk():
        raise HTTPException(status_code=422, detail="不能写未来的日记，只能写今天或过去的日期")
    if not payload.content.strip():
        _clear(db)
        return None
    if db.scalar(select(Entry.id).where(Entry.entry_date == payload.entry_date)) is not None:
        # Reject a late autosave for a day that became a saved entry while the
        # request was in flight. Without this, an older snapshot could become a
        # new-diary draft again.
        raise HTTPException(status_code=409, detail="这一天已经保存为日记，不能再保存草稿")

    now = utcnow()
    statement = sqlite_insert(Draft).values(
        id=DRAFT_ID,
        entry_date=payload.entry_date,
        content=payload.content,
        updated_at=now,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[Draft.id],
        set_={
            "entry_date": payload.entry_date,
            "content": payload.content,
            "updated_at": now,
        },
    )
    db.execute(statement)
    db.commit()
    draft = db.get(Draft, DRAFT_ID, populate_existing=True)
    return DraftRead.model_validate(draft)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft(db: Session = Depends(get_db)):
    _clear(db)
    return None


def _clear(db: Session) -> None:
    draft = db.get(Draft, DRAFT_ID)
    if draft is not None:
        db.delete(draft)
        db.commit()
