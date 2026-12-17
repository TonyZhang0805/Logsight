from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.api.conversations import MAX_MESSAGE_CHARS
from app.chat.pipeline import MAX_TOOL_CALLS
from app.core.config import get_settings
from app.core.db import get_db
from app.models import (
    AskRun,
    Conversation,
    DiaryMeta,
    Draft,
    Entry,
    EntryDraft,
    EntryExtraction,
    Feedback,
    Insight,
    InsightEvidence,
    Message,
    RecentCard,
    Review,
    ReviewChange,
    Run,
)
from app.schemas import EntryRead
from app.services.diary import bump_revision, get_coverage
from app.services.web_search import NullProvider, get_web_search_provider

router = APIRouter(prefix="/api", tags=["system"])


def _effective_mode(settings) -> str:
    if settings.llm_mode == "deepseek" and settings.deepseek_api_key:
        return "deepseek"
    return "mock"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    settings = get_settings()
    coverage = get_coverage(db)
    return {
        "mode": _effective_mode(settings),
        "model": settings.agent_model,
        "web_search_enabled": not isinstance(
            get_web_search_provider(settings), NullProvider
        ),
        "diary": {
            "first_date": coverage.first_date.isoformat() if coverage.first_date else None,
            "last_date": coverage.last_date.isoformat() if coverage.last_date else None,
            "count": coverage.count,
        },
        "limits": {
            "max_message_chars": MAX_MESSAGE_CHARS,
            "max_tool_calls": MAX_TOOL_CALLS,
        },
    }


@router.get("/export")
def export(format: str = Query("json", pattern="^(json|md)$"), db: Session = Depends(get_db)):
    entries = list(db.scalars(select(Entry).order_by(Entry.entry_date.asc())).all())
    conversations = list(
        db.scalars(select(Conversation).order_by(Conversation.created_at.asc())).all()
    )
    messages = list(
        db.scalars(select(Message).order_by(Message.conversation_id, Message.created_at)).all()
    )
    cards = list(
        db.scalars(select(RecentCard).order_by(RecentCard.diary_revision.asc())).all()
    )

    if format == "json":
        payload = {
            "app": "Logsight",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "entries": [
                EntryRead.model_validate(entry).model_dump(mode="json") for entry in entries
            ],
            "conversations": [
                {
                    "id": item.id,
                    "title": item.title,
                    "created_at": _iso(item.created_at),
                    "updated_at": _iso(item.updated_at),
                    "message_count": item.message_count,
                }
                for item in conversations
            ],
            "messages": [
                {
                    "id": item.id,
                    "conversation_id": item.conversation_id,
                    "role": item.role,
                    "content": item.content,
                    "status": item.status,
                    "answer_type": item.answer_type,
                    "evidence": item.evidence_json,
                    "used_ranges": item.used_ranges_json,
                    "web_sources": item.web_sources_json,
                    "web_searches": item.web_searches_json,
                    "created_at": _iso(item.created_at),
                }
                for item in messages
            ],
            "recent_cards": [
                {
                    "id": item.id,
                    "diary_revision": item.diary_revision,
                    "observation": item.observation,
                    "suggestions": item.suggestions_json,
                    "evidence": item.evidence_json,
                    "range": item.range_json,
                    "created_at": _iso(item.created_at),
                }
                for item in cards
            ],
        }
        return JSONResponse(
            payload,
            headers={"Content-Disposition": "attachment; filename=logsight-export.json"},
        )

    lines = [
        "# Logsight export",
        "",
        f"导出时间：{datetime.now(timezone.utc).isoformat()}",
        "",
        "## 日记",
        "",
    ]
    for entry in entries:
        lines.extend([f"### {entry.entry_date.isoformat()}", "", entry.content, ""])
    lines.extend(["## 回忆会话", ""])
    by_conversation: dict[str, list[Message]] = {}
    for message in messages:
        by_conversation.setdefault(message.conversation_id, []).append(message)
    for conversation in conversations:
        lines.extend([f"### {conversation.title}", ""])
        for message in by_conversation.get(conversation.id, []):
            speaker = "你" if message.role == "user" else "Logsight"
            lines.extend([f"**{speaker}**：{message.content}", ""])
    lines.extend(["## 最近卡", ""])
    for card in cards:
        lines.extend([f"- revision {card.diary_revision}：{card.observation}", ""])
    return Response(
        "\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=logsight-export.md"},
    )


@router.delete("/data", status_code=status.HTTP_204_NO_CONTENT)
def delete_all_data(db: Session = Depends(get_db)):
    db.execute(delete(Message))
    db.execute(delete(Conversation))
    db.execute(delete(RecentCard))
    db.execute(delete(Feedback))
    db.execute(delete(InsightEvidence))
    db.execute(delete(Insight))
    db.execute(delete(ReviewChange))
    db.execute(delete(AskRun))
    db.execute(delete(Run))
    db.execute(delete(Review))
    db.execute(delete(EntryExtraction))
    db.execute(delete(EntryDraft))
    db.execute(delete(Entry))
    db.execute(delete(Draft))
    # Keep the singleton and advance its revision. The revision is the identity
    # that in-flight card generations compare against; resetting it to zero lets
    # a pre-wipe generation collide with a new diary's revision. The id/row is
    # not diary content, and keeping it also makes the wipe monotonic.
    bump_revision(db)
    db.execute(
        update(DiaryMeta).where(DiaryMeta.id == 1).values(generating_revision=None)
    )
    db.commit()
    return None
