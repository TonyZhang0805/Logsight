from __future__ import annotations

from datetime import date, datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_serializer


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


class EntryCreate(BaseModel):
    entry_date: date
    content: str = Field(min_length=1, max_length=5000)


class EntryUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=5000)


class EntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    entry_date: date
    content: str
    content_hash: str
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_datetimes(self, value: datetime) -> str:
        return _iso(value) or ""


class EntryDraftUpsert(BaseModel):
    content: str = Field(max_length=5000)
    base_content_hash: str | None = None


class EntryDraftRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    content: str
    updated_at: datetime

    @field_serializer("updated_at")
    def serialize_updated_at(self, value: datetime) -> str:
        return _iso(value) or ""


class DraftUpsert(BaseModel):
    entry_date: date
    content: str = Field(max_length=5000)


class DraftRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    entry_date: date
    content: str
    updated_at: datetime

    @field_serializer("updated_at")
    def serialize_updated_at(self, value: datetime) -> str:
        return _iso(value) or ""
