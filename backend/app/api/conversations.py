"""Conversation CRUD plus the streaming chat endpoint (design §6.4, §6.11).

Conversations are independent hard-deleted windows onto the diary; the current
recent card is a live global block, never a message. The SSE endpoint runs one
pipeline task per request and bridges its events through an ``asyncio.Queue`` so
a client disconnect cancels the task (the user message stays, the assistant
message is not written).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cards.generator import current_card, serialize_card
from app.chat.pipeline import ChatPipeline
from app.chat.schemas import (
    ChatEvent,
    ChatEvidence,
    ConversationRead,
    MessageRead,
    TimeRange,
    WebSearchRecord,
    WebSource,
)
from app.core.config import get_settings
from app.core.db import SessionLocal, get_db
from app.engine import get_engine
from app.models import Conversation, Entry, Message
from app.services.web_search import get_web_search_provider

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/conversations", tags=["conversations"])

MAX_MESSAGE_CHARS = 4000
PREVIEW_CHARS = 60
ACTIVE: set[str] = set()


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    allow_web: bool = False
    # Optional hint for a suggestion clicked from a recent card. The pipeline
    # re-checks that it is the current card and that content is one of its
    # suggestions before using its range for time resolution.
    source_card_id: str | None = Field(default=None, max_length=64)

    @field_validator("content")
    @classmethod
    def strip_content(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("content cannot be blank")
        return stripped


def get_chat_engine() -> Any:
    """FastAPI dependency seam so tests can inject a deterministic engine."""
    return get_engine(get_settings())


def _get_or_404(db: Session, conversation_id: str) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")
    return conversation


def _last_message(db: Session, conversation_id: str) -> Message | None:
    return db.scalar(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    )


def _preview(message: Message | None) -> str | None:
    if message is None:
        return None
    text = re.sub(r"\s+", " ", message.content or "").strip()
    if len(text) <= PREVIEW_CHARS:
        return text
    return text[:PREVIEW_CHARS] + "…"


def serialize_conversation(
    conversation: Conversation, last_message: Message | None = None
) -> dict[str, Any]:
    payload = ConversationRead.model_validate(conversation).model_dump(mode="json")
    payload["last_message_preview"] = _preview(last_message)
    return payload


def serialize_message(db: Session, message: Message) -> dict[str, Any]:
    """Enrich cited evidence with its current diary state; never expose uncited entries."""
    evidence: list[ChatEvidence] = []
    for item in message.evidence_json or []:
        try:
            parsed = ChatEvidence.model_validate(item)
        except Exception:  # noqa: BLE001 - malformed old rows must not break the chat
            continue
        current = db.get(Entry, parsed.entry_id)
        parsed.entry_exists = current is not None
        parsed.entry_changed = bool(
            current is not None and current.content_hash != parsed.content_hash
        )
        evidence.append(parsed)

    ranges: list[TimeRange] = []
    for item in message.used_ranges_json or []:
        try:
            ranges.append(TimeRange.model_validate(item))
        except Exception:  # noqa: BLE001
            continue

    sources: list[WebSource] = []
    for item in message.web_sources_json or []:
        try:
            sources.append(WebSource.model_validate(item))
        except Exception:  # noqa: BLE001
            continue

    searches: list[WebSearchRecord] | None = None
    if message.web_searches_json is not None:
        searches = []
        for item in message.web_searches_json or []:
            try:
                searches.append(WebSearchRecord.model_validate(item))
            except Exception:  # noqa: BLE001
                continue

    return MessageRead(
        id=message.id,
        role=message.role,
        content=message.content or "",
        status=message.status,
        answer_type=message.answer_type,
        evidence=evidence,
        used_ranges=ranges,
        web_sources=sources,
        web_searches=searches,
        created_at=message.created_at,
    ).model_dump(mode="json")


def _recent_card_payload(db: Session) -> dict[str, Any] | None:
    card = current_card(db)
    if card is None:
        return None
    return serialize_card(db, card).model_dump(mode="json")


def _encode_event(event: ChatEvent) -> str:
    data = json.dumps(event.data, ensure_ascii=False)
    return f"event: {event.event}\ndata: {data}\n\n"


@router.get("")
def list_conversations(db: Session = Depends(get_db)):
    conversations = list(
        db.scalars(
            select(Conversation).order_by(
                Conversation.updated_at.desc(), Conversation.created_at.desc()
            )
        ).all()
    )
    return {
        "items": [
            serialize_conversation(conversation, _last_message(db, conversation.id))
            for conversation in conversations
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_conversation(db: Session = Depends(get_db)):
    conversation = Conversation(title="新回忆")
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return {
        "conversation": serialize_conversation(conversation),
        "recent_card": _recent_card_payload(db),
    }


@router.get("/{conversation_id}")
def get_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conversation = _get_or_404(db, conversation_id)
    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at, Message.id)
        ).all()
    )
    return {
        "conversation": serialize_conversation(
            conversation, messages[-1] if messages else None
        ),
        "messages": [serialize_message(db, message) for message in messages],
        "recent_card": _recent_card_payload(db),
    }


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conversation = _get_or_404(db, conversation_id)
    db.delete(conversation)
    db.commit()
    return None


@router.post("/{conversation_id}/messages")
async def post_message(
    conversation_id: str,
    payload: MessageCreate,
    engine: Any = Depends(get_chat_engine),
    db: Session = Depends(get_db),
):
    _get_or_404(db, conversation_id)
    if conversation_id in ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="这个会话正在回答中"
        )

    settings = get_settings()
    pipeline = ChatPipeline(
        SessionLocal, engine, get_web_search_provider(settings), settings
    )
    queue: asyncio.Queue[ChatEvent | None] = asyncio.Queue()
    ACTIVE.add(conversation_id)

    async def produce() -> None:
        try:
            await pipeline.run(
                conversation_id,
                payload.content,
                payload.allow_web,
                queue.put,
                source_card_id=payload.source_card_id,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the pipeline already emitted an error event
            logger.info("chat stream failed: conversation=%s", conversation_id)
        finally:
            queue.put_nowait(None)
            ACTIVE.discard(conversation_id)

    async def event_stream():
        task = asyncio.create_task(produce())
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield _encode_event(event)
        finally:
            ACTIVE.discard(conversation_id)
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
