from collections.abc import Generator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


class Base(DeclarativeBase):
    pass


def init_fts(bind=None) -> None:
    target = bind or engine
    with target.begin() as conn:
        conn.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts "
                "USING fts5(content, entry_date UNINDEXED, entry_id UNINDEXED)"
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS entries_ai AFTER INSERT ON entries BEGIN
                  INSERT INTO entries_fts(rowid, content, entry_date, entry_id)
                  VALUES (new.rowid, new.content, new.entry_date, new.id);
                END
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS entries_ad AFTER DELETE ON entries BEGIN
                  DELETE FROM entries_fts WHERE rowid = old.rowid;
                END
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS entries_au AFTER UPDATE ON entries BEGIN
                  DELETE FROM entries_fts WHERE rowid = old.rowid;
                  INSERT INTO entries_fts(rowid, content, entry_date, entry_id)
                  VALUES (new.rowid, new.content, new.entry_date, new.id);
                END
                """
            )
        )


def _ensure_web_search_column(bind=None) -> None:
    """Bring pre-existing local DBs up to the message web-search trace schema.

    This project historically created local databases with ``create_all``
    rather than an Alembic baseline, so an added column is not applied by
    ``create_all``. Keep the local single-user DB forward-compatible; fresh
    databases and the Alembic migration agree on the same nullable column.
    """
    target = bind or engine
    inspector = inspect(target)
    if "messages" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("messages")}
    if "web_searches_json" in columns:
        return
    with target.begin() as connection:
        connection.execute(text("ALTER TABLE messages ADD COLUMN web_searches_json JSON"))


def init_db(bind=None) -> None:
    from app import models  # noqa: F401  (register models)

    target = bind or engine
    Base.metadata.create_all(target)
    _ensure_web_search_column(target)
    init_fts(target)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_session() -> Session:
    return SessionLocal()
