from sqlalchemy import func, select

from app.models import AppMeta, Entry
from app.seed import AUTO_SEED_MARKER_KEY, load_corpus, seed_once
from app.services.diary import get_revision


def _corpus(tmp_path):
    directory = tmp_path / "diary"
    directory.mkdir()
    (directory / "2026-06.md").write_text(
        "## 2026-06-01 周一\n\n这是临时语料里的第一篇日记。\n",
        encoding="utf-8",
    )
    return directory


def test_seed_once_does_not_refill_after_delete_all(client, db, tmp_path):
    directory = _corpus(tmp_path)

    assert seed_once(db, directory) == 1
    assert db.scalar(select(func.count()).select_from(Entry)) == 1
    assert db.get(AppMeta, AUTO_SEED_MARKER_KEY) is not None

    assert client.delete("/api/data").status_code == 204
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Entry)) == 0

    assert seed_once(db, directory) == 0
    assert db.scalar(select(func.count()).select_from(Entry)) == 0
    assert db.get(AppMeta, AUTO_SEED_MARKER_KEY) is not None


def test_load_corpus_bumps_revision_only_when_entries_change(db, tmp_path):
    directory = _corpus(tmp_path)

    assert load_corpus(db, directory) == 1
    db.expire_all()
    first = get_revision(db)

    assert load_corpus(db, directory) == 0
    db.expire_all()
    assert get_revision(db) == first

    (directory / "2026-06-02.md").write_text(
        "## 2026-06-02 周二\n\n这是后来补进来的第二篇日记。\n",
        encoding="utf-8",
    )
    assert load_corpus(db, directory) == 1
    db.expire_all()
    assert get_revision(db) == first + 1
