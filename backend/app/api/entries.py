from __future__ import annotations

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.cards.generator import refresh_recent_card
from app.core.db import get_db
from app.core.hash import hash_content
from app.models import Draft, Entry, EntryDraft, utcnow
from app.schemas import (
    EntryCreate,
    EntryDraftRead,
    EntryDraftUpsert,
    EntryRead,
    EntryUpdate,
)
from app.services.diary import bump_revision, nearest_available_date, today_hk

router = APIRouter(prefix="/api/entries", tags=["entries"])

PAGE_SIZE_DEFAULT = 10
PAGE_SIZE_MAX = 10


class EntryPageRead(BaseModel):
    items: list[EntryRead]
    total: int
    page: int
    page_size: int


@router.get("", response_model=list[EntryRead])
def list_entries(
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    q: str | None = Query(None, max_length=200),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(Entry)
    if date_from:
        stmt = stmt.where(Entry.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(Entry.entry_date <= date_to)

    if q:
        try:
            fts_sql = "SELECT entry_id FROM entries_fts WHERE entries_fts MATCH :q"
            params: dict[str, object] = {"q": q, "limit": limit}
            if date_from:
                fts_sql += " AND entry_date >= :fts_from"
                params["fts_from"] = date_from.isoformat()
            if date_to:
                fts_sql += " AND entry_date <= :fts_to"
                params["fts_to"] = date_to.isoformat()
            fts_sql += " ORDER BY rank LIMIT :limit"
            rows = db.execute(text(fts_sql), params).all()
            ids = [row[0] for row in rows]
        except Exception:
            ids = []
        if ids:
            found = list(db.scalars(stmt.where(Entry.id.in_(ids))).all())
            order = {entry_id: index for index, entry_id in enumerate(ids)}
            found.sort(key=lambda item: order.get(item.id, 999))
            return [EntryRead.model_validate(item) for item in found]
        stmt = stmt.where(Entry.content.contains(q, autoescape=True))

    entries = list(
        db.scalars(stmt.order_by(Entry.entry_date.desc()).limit(limit)).all()
    )
    return [EntryRead.model_validate(item) for item in entries]


@router.get("/page", response_model=EntryPageRead)
def list_entries_page(
    q: str | None = Query(None, max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(PAGE_SIZE_DEFAULT, ge=1, le=PAGE_SIZE_MAX),
    db: Session = Depends(get_db),
):
    stmt = select(Entry)
    if q:
        try:
            rows = db.execute(
                text(
                    "SELECT entry_id FROM entries_fts WHERE entries_fts MATCH :q "
                    "ORDER BY rank LIMIT 500"
                ),
                {"q": q},
            ).all()
            ids = [row[0] for row in rows]
        except Exception:
            ids = []
        stmt = (
            stmt.where(Entry.id.in_(ids))
            if ids
            else stmt.where(Entry.content.contains(q, autoescape=True))
        )

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    items = list(
        db.scalars(
            stmt.order_by(Entry.entry_date.desc(), Entry.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return EntryPageRead(
        items=[EntryRead.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=EntryRead, status_code=status.HTTP_201_CREATED)
def create_entry(payload: EntryCreate, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    if payload.entry_date > today_hk():
        raise HTTPException(status_code=422, detail="不能写未来的日记，只能写今天或过去的日期")
    exists = db.scalar(select(Entry).where(Entry.entry_date == payload.entry_date))
    if exists is not None:
        raise HTTPException(status_code=409, detail="这一天已经有日记")
    entry = Entry(
        entry_date=payload.entry_date,
        content=payload.content,
        content_hash=hash_content(payload.content),
    )
    db.add(entry)
    revision = bump_revision(db)
    draft = db.get(Draft, 1)
    if draft is not None:
        db.delete(draft)
    try:
        db.commit()
    except IntegrityError:
        # The pre-check above is not atomic: another request can insert the
        # same day before this transaction commits. The unique date constraint
        # is the final arbiter; map that race to the normal 409 response.
        db.rollback()
        if db.scalar(select(Entry.id).where(Entry.entry_date == payload.entry_date)) is not None:
            raise HTTPException(status_code=409, detail="这一天已经有日记") from None
        raise
    db.refresh(entry)
    background_tasks.add_task(refresh_recent_card, revision)
    return EntryRead.model_validate(entry)


@router.get("/available-date")
def available_entry_date(response: Response, db: Session = Depends(get_db)):
    """Default date for a new diary: today, else the nearest earlier free day."""
    response.headers["Cache-Control"] = "no-store"
    return {"date": nearest_available_date(db).isoformat()}


@router.get("/{entry_id}", response_model=EntryRead)
def get_entry(entry_id: str, db: Session = Depends(get_db)):
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="日记不存在")
    return EntryRead.model_validate(entry)


@router.patch("/{entry_id}", response_model=EntryRead)
def update_entry(entry_id: str, payload: EntryUpdate, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="日记不存在")
    entry.content = payload.content
    entry.content_hash = hash_content(payload.content)
    db.add(entry)
    _delete_entry_draft(db, entry_id)
    revision = bump_revision(db)
    db.commit()
    db.refresh(entry)
    background_tasks.add_task(refresh_recent_card, revision)
    return EntryRead.model_validate(entry)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(entry_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="日记不存在")
    db.delete(entry)
    revision = bump_revision(db)
    db.commit()
    background_tasks.add_task(refresh_recent_card, revision)
    return None


def _delete_entry_draft(db: Session, entry_id: str) -> None:
    draft = db.get(EntryDraft, entry_id)
    if draft is not None:
        db.delete(draft)


@router.get("/{entry_id}/draft", response_model=EntryDraftRead | None)
def get_entry_draft(entry_id: str, db: Session = Depends(get_db)):
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="日记不存在")
    draft = db.get(EntryDraft, entry_id)
    if draft is None:
        return None
    if draft.content.strip() == entry.content.strip():
        db.delete(draft)
        db.commit()
        return None
    return EntryDraftRead.model_validate(draft)


@router.put("/{entry_id}/draft", response_model=EntryDraftRead | None)
def save_entry_draft(
    entry_id: str, payload: EntryDraftUpsert, db: Session = Depends(get_db)
):
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="日记不存在")
    if payload.base_content_hash is not None and payload.base_content_hash != entry.content_hash:
        raise HTTPException(status_code=409, detail="这篇日记已经更新，请重新打开编辑")
    if payload.content.strip() == entry.content.strip():
        _delete_entry_draft(db, entry_id)
        db.commit()
        return None

    draft = db.get(EntryDraft, entry_id)
    if draft is None:
        draft = EntryDraft(entry_id=entry_id, content=payload.content)
        db.add(draft)
    else:
        draft.content = payload.content
        draft.updated_at = utcnow()
    db.commit()
    db.refresh(draft)
    return EntryDraftRead.model_validate(draft)


@router.delete("/{entry_id}/draft", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry_draft(entry_id: str, db: Session = Depends(get_db)):
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="日记不存在")
    _delete_entry_draft(db, entry_id)
    db.commit()
    return None
