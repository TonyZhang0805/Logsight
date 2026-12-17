from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import conversations, draft, entries, recent_card, system
from app.cards.generator import reset_generating_revision
from app.core.config import get_settings
from app.core.db import SessionLocal, init_db
from app.seed import seed_once

logger = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _startup() -> None:
    settings = get_settings()
    init_db()
    session = SessionLocal()
    try:
        reset_generating_revision(session)
        if settings.auto_seed and settings.data_dir.exists():
            seeded = seed_once(session, settings.data_dir)
            if seeded:
                logger.info("seeded %s diary entries", seeded)
    finally:
        session.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _startup()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Logsight", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(entries.router)
    app.include_router(draft.router)
    app.include_router(conversations.router)
    app.include_router(recent_card.router)
    app.include_router(system.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": "0.1.0"}

    dist = REPO_ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="frontend")

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8010, reload=True)
