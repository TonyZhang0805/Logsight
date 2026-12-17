from app.cards.generator import reset_generating_revision
from app.models import DiaryMeta
from app.services.diary import bump_revision, get_or_create_meta


def test_startup_clears_a_stale_generation_lock(db):
    from app.main import _startup

    revision = bump_revision(db)
    meta = get_or_create_meta(db)
    meta.generating_revision = revision
    db.commit()

    _startup()
    db.expire_all()

    meta = db.get(DiaryMeta, 1)
    assert meta is not None
    assert meta.generating_revision is None


def test_reset_generating_revision_is_a_noop_without_meta(db):
    reset_generating_revision(db)
    assert db.get(DiaryMeta, 1) is None
