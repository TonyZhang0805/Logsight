"""Diary retrieval: range reads, keyword search (FTS5 + LIKE fallback), single entry."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import Session

from app.chat.schemas import TimeRange
from app.models import Entry


def entries_in_ranges(db: Session, ranges: Sequence[TimeRange]) -> list[Entry]:
    """Every entry inside the union of ``ranges``, ascending by date.

    An empty range list means "no time scope" and returns nothing: the chat
    pipeline must never silently read the whole diary.
    """
    spans = list(ranges or [])
    if not spans:
        return []
    conditions = [
        and_(Entry.entry_date >= span.start, Entry.entry_date <= span.end) for span in spans
    ]
    stmt = select(Entry).where(or_(*conditions)).order_by(Entry.entry_date, Entry.id)
    return list(db.scalars(stmt).all())


def _fts_ids(db: Session, query: str, candidate_limit: int) -> list[str]:
    """FTS5 ids in relevance order; empty when FTS is missing or cannot parse the query."""
    try:
        rows = db.execute(
            text(
                "SELECT entry_id FROM entries_fts WHERE entries_fts MATCH :q "
                "ORDER BY rank LIMIT :limit"
            ),
            {"q": query, "limit": candidate_limit},
        ).all()
    except Exception:  # noqa: BLE001 - FTS absence / syntax errors fall back to LIKE
        return []
    return [str(row[0]) for row in rows]


def search_entries(
    db: Session,
    query: str,
    ranges: Sequence[TimeRange] | None = None,
    limit: int = 5,
) -> list[Entry]:
    """Search diary content with FTS5, falling back to LIKE.

    ``ranges`` limits the search to a union of date ranges; ``None`` searches
    the whole diary (used by explicit tool calls). FTS5 does not segment
    Chinese, so Chinese keywords usually arrive through the LIKE fallback.
    """
    needle = (query or "").strip()
    if not needle or limit <= 0:
        return []

    spans = list(ranges or [])
    range_clause = None
    if spans:
        range_clause = or_(
            *[and_(Entry.entry_date >= span.start, Entry.entry_date <= span.end) for span in spans]
        )

    def scoped(stmt):
        return stmt.where(range_clause) if range_clause is not None else stmt

    ids = _fts_ids(db, needle, limit * 4)
    if ids:
        order = {entry_id: index for index, entry_id in enumerate(ids)}
        found = list(db.scalars(scoped(select(Entry).where(Entry.id.in_(ids)))).all())
        found.sort(key=lambda item: order.get(item.id, len(order)))
        if found:
            return found[:limit]

    terms = [term for term in needle.split() if term][:5] or [needle]
    like_stmt = scoped(
        select(Entry).where(
            or_(*[Entry.content.contains(term, autoescape=True) for term in terms])
        )
    )
    stmt = like_stmt.order_by(Entry.entry_date.desc()).limit(limit)
    return list(db.scalars(stmt).all())


def get_entry(db: Session, entry_id: str) -> Entry | None:
    """One entry by id; tolerates whitespace and empty ids from the model."""
    cleaned = (entry_id or "").strip()
    if not cleaned:
        return None
    return db.get(Entry, cleaned)
