from __future__ import annotations

import argparse
import re
from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal, init_db
from app.core.hash import hash_content
from app.models import AppMeta, Entry
from app.services.diary import bump_revision

AUTO_SEED_MARKER_KEY = "v2.auto_seed_done"

HEADING = re.compile(
    r"^## (\d{4}-\d{2}-\d{2}) 周[一二三四五六日]\s*\n+(.*?)(?=^## |\Z)",
    re.MULTILINE | re.DOTALL,
)


def parse_corpus(path: Path) -> list[tuple[str, str]]:
    text = path.read_text(encoding="utf-8")
    return [(match.group(1), match.group(2).strip()) for match in HEADING.finditer(text)]


def load_corpus(session: Session, corpus_dir: Path) -> int:
    count = 0
    for file in sorted(corpus_dir.glob("*.md")):
        if file.name.startswith("_"):
            continue
        for date_text, content in parse_corpus(file):
            entry_date = date.fromisoformat(date_text)
            entry = session.scalar(select(Entry).where(Entry.entry_date == entry_date))
            digest = hash_content(content)
            if entry is None:
                session.add(Entry(entry_date=entry_date, content=content, content_hash=digest))
                count += 1
            elif entry.content_hash != digest:
                entry.content = content
                entry.content_hash = digest
                count += 1
    if count:
        # Seeding or refreshing entries is a diary mutation; advance the same
        # revision so the current recent card does not silently stay stale.
        bump_revision(session)
    session.commit()
    return count


def seed_if_empty(session: Session, corpus_dir: Path) -> int:
    total = session.scalar(select(func.count()).select_from(Entry)) or 0
    if total:
        return 0
    return load_corpus(session, corpus_dir)


def seed_once(session: Session, corpus_dir: Path) -> int:
    """Auto-seed a local corpus once; a later empty DB means the user wiped it.

    The marker lives in AppMeta, which DELETE /api/data intentionally leaves
    alone. Existing non-empty databases get a marker on their first start.
    """
    if session.get(AppMeta, AUTO_SEED_MARKER_KEY) is not None:
        return 0
    seeded = seed_if_empty(session, corpus_dir)
    total = session.scalar(select(func.count()).select_from(Entry)) or 0
    if seeded or total:
        session.add(AppMeta(key=AUTO_SEED_MARKER_KEY, value="1"))
        session.commit()
    return seeded


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=None)
    args = parser.parse_args()
    settings = get_settings()
    init_db()
    corpus_dir = Path(args.dir) if args.dir else settings.data_dir
    session = SessionLocal()
    try:
        count = load_corpus(session, corpus_dir)
        print(f"loaded/updated {count} entries from {corpus_dir}")
    finally:
        session.close()


if __name__ == "__main__":
    main()
