from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid4())


class Entry(Base):
    __tablename__ = "entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    entry_date: Mapped[date] = mapped_column(Date, unique=True, index=True)
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Draft(Base):
    """The single unsaved diary draft shared by the list and focus-writing pages."""

    __tablename__ = "drafts"
    __table_args__ = (CheckConstraint("id = 1", name="ck_drafts_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    entry_date: Mapped[date] = mapped_column(Date)
    content: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class EntryDraft(Base):
    """An unsaved edit for an existing diary entry, keyed by the entry."""

    __tablename__ = "entry_drafts"

    entry_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entries.id", ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# v1 review-era tables. Current APIs no longer read them; DELETE /api/data uses
# these models to clear data left in existing local databases. AppMeta also
# stores the one-time auto-seed marker.
class EntryExtraction(Base):
    __tablename__ = "entry_extractions"
    __table_args__ = (
        UniqueConstraint("entry_id", "content_hash", "prompt_version", "model", name="uq_extraction_cache"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    entry_id: Mapped[str] = mapped_column(String(36), ForeignKey("entries.id", ondelete="CASCADE"), index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    dataset_version: Mapped[str] = mapped_column(String(64))
    previous_review_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    entry_count: Mapped[int] = mapped_column(Integer, default=0)
    entry_ids: Mapped[list] = mapped_column(JSON, default=list)
    pipeline_version: Mapped[str] = mapped_column(String(40), default="v1")
    prompt_version: Mapped[str] = mapped_column(String(40), default="v1")
    model_config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    progress: Mapped[dict] = mapped_column(JSON, default=dict)
    report_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    insights: Mapped[list["Insight"]] = relationship(
        back_populates="review", cascade="all, delete-orphan", order_by="Insight.created_at"
    )
    changes: Mapped[list["ReviewChange"]] = relationship(
        back_populates="review", cascade="all, delete-orphan"
    )


class Insight(Base):
    __tablename__ = "insights"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(String(36), ForeignKey("reviews.id", ondelete="CASCADE"), index=True)
    dimension: Mapped[str] = mapped_column(String(30), index=True)
    insight_type: Mapped[str] = mapped_column(String(30))
    claim: Mapped[str] = mapped_column(Text)
    why_now: Mapped[str] = mapped_column(Text)
    confidence: Mapped[str] = mapped_column(String(10), default="medium")
    relation_to_previous: Mapped[str | None] = mapped_column(String(20), nullable=True)
    previous_insight_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    review: Mapped[Review] = relationship(back_populates="insights")
    evidence: Mapped[list["InsightEvidence"]] = relationship(
        back_populates="insight", cascade="all, delete-orphan"
    )


class InsightEvidence(Base):
    __tablename__ = "insight_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    insight_id: Mapped[str] = mapped_column(String(36), ForeignKey("insights.id", ondelete="CASCADE"), index=True)
    entry_id: Mapped[str] = mapped_column(String(36), index=True)
    quote: Mapped[str] = mapped_column(Text)
    entry_date: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)

    insight: Mapped[Insight] = relationship(back_populates="evidence")


class ReviewChange(Base):
    __tablename__ = "review_changes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(String(36), ForeignKey("reviews.id", ondelete="CASCADE"), index=True)
    insight_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    change_type: Mapped[str] = mapped_column(String(20))
    previous_insight_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")

    review: Mapped[Review] = relationship(back_populates="changes")


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    insight_id: Mapped[str] = mapped_column(String(36), ForeignKey("insights.id", ondelete="CASCADE"), index=True)
    rating: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    review_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    ask_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    node: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80), default="")
    prompt_version: Mapped[str] = mapped_column(String(40), default="")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AskRun(Base):
    __tablename__ = "ask_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    question: Mapped[str] = mapped_column(Text)
    insight_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="succeeded")
    answer: Mapped[str] = mapped_column(Text, default="")
    evidence_json: Mapped[list] = mapped_column(JSON, default=list)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppMeta(Base):
    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class DiaryMeta(Base):
    __tablename__ = "diary_meta"
    __table_args__ = (CheckConstraint("id = 1", name="ck_diary_meta_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    generating_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(Text, default="新回忆")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True
    )
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message_count: Mapped[int] = mapped_column(Integer, default=0)

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="complete")
    answer_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    evidence_json: Mapped[list] = mapped_column(JSON, default=list)
    used_ranges_json: Mapped[list] = mapped_column(JSON, default=list)
    web_sources_json: Mapped[list] = mapped_column(JSON, default=list)
    web_searches_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    card_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class RecentCard(Base):
    __tablename__ = "recent_cards"
    __table_args__ = (UniqueConstraint("diary_revision", name="uq_recent_card_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    diary_revision: Mapped[int] = mapped_column(Integer)
    observation: Mapped[str] = mapped_column(Text)
    suggestions_json: Mapped[list] = mapped_column(JSON)
    evidence_json: Mapped[list] = mapped_column(JSON)
    range_json: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="ready")
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
