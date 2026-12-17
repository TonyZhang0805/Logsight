from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

RangeRole = Literal["primary", "comparison", "context"]
AnswerType = Literal["recall", "clarify", "refusal", "support"]
ConfidenceLevel = Literal["high", "medium", "low"]
EventName = Literal[
    "status", "ranges", "draft", "token", "replace", "retract", "evidence", "web_sources", "done", "error"
]
ToolName = Literal["search_entries", "get_entry", "web_search"]
WebSearchStatus = Literal[
    "ok", "no_results", "failed", "blocked", "disabled", "unavailable", "invalid"
]

TOOL_NAMES = {"search_entries", "get_entry", "web_search"}


def _iso_utc(value: datetime) -> str:
    """Serialize the naive UTC datetimes SQLite returns with an explicit offset."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()

_ANSWER_TYPE_ALIASES = {
    "recall": "recall",
    "memory": "recall",
    "fact": "recall",
    "answer": "recall",
    "chat": "recall",
    "回忆": "recall",
    "澄清": "clarify",
    "clarify": "clarify",
    "clarification": "clarify",
    "question": "clarify",
    "ask": "clarify",
    "refusal": "refusal",
    "refuse": "refusal",
    "no_evidence": "refusal",
    "not_found": "refusal",
    "insufficient": "refusal",
    "拒绝": "refusal",
    "support": "support",
    "empathy": "support",
    "comfort": "support",
    "care": "support",
    "安慰": "support",
}

_QUESTION_TYPES = {
    "fact",
    "growth",
    "mood",
    "achievement",
    "failure",
    "anchor",
    "meta",
    "ambiguous",
}

_QUESTION_TYPE_ALIASES = {
    "事实": "fact",
    "成长": "growth",
    "心情": "mood",
    "情绪": "mood",
    "成就": "achievement",
    "失败": "failure",
    "锚点": "anchor",
    "元": "meta",
    "模糊": "ambiguous",
}

_CONFIDENCE_ALIASES = {
    "high": "high",
    "medium": "medium",
    "low": "low",
    "高": "high",
    "中": "medium",
    "低": "low",
}

_ROLE_ALIASES = {
    "primary": "primary",
    "main": "primary",
    "主": "primary",
    "comparison": "comparison",
    "compare": "comparison",
    "对比": "comparison",
    "context": "context",
    "背景": "context",
}

_ACTION_TOOL_ALIASES = {"tool", "tool_call", "use_tool", "call_tool", "tool_use"}
_ACTION_ANSWER_ALIASES = {"answer", "final", "final_answer", "respond", "reply"}


def _text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in ("text", "content", "answer", "note", "value", "summary"):
            if value.get(key) is not None:
                return str(value[key])
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "；".join(str(item) for item in value)
    return str(value)


def _answer_type(value: object) -> str:
    text = str(value or "").strip().lower()
    return _ANSWER_TYPE_ALIASES.get(text, "recall")


def _question_type(value: object) -> str:
    text = str(value or "").strip()
    lowered = text.lower()
    if lowered in _QUESTION_TYPES:
        return lowered
    return _QUESTION_TYPE_ALIASES.get(text, "ambiguous")


def _confidence(value: object) -> str:
    text = str(value or "").strip().lower()
    return _CONFIDENCE_ALIASES.get(text, "medium")


def _role(value: object) -> str:
    text = str(value or "").strip().lower()
    return _ROLE_ALIASES.get(text, "primary")


def _range_items(value: object) -> object:
    if isinstance(value, dict):
        return [value]
    return value


def _urls(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        url = value.get("url") or value.get("link")
        return [str(url)] if url else []
    if isinstance(value, list):
        urls: list[str] = []
        for item in value:
            if isinstance(item, str) and item.strip():
                urls.append(item)
            elif isinstance(item, dict):
                url = item.get("url") or item.get("link")
                if url:
                    urls.append(str(url))
        return urls
    return []


def _normalize_answer_payload(data: Any) -> Any:
    """Tolerate the live model's small shape deviations (singular ranges, nulls)."""
    if isinstance(data, str):
        return {"answer": data}
    if not isinstance(data, dict):
        return data
    data = dict(data)
    used = data.get("used_ranges")
    if used is None or used == "" or used == ():
        for key in ("used_range", "ranges", "range", "time_ranges"):
            if data.get(key) is not None and data.get(key) != "":
                data["used_ranges"] = _range_items(data[key])
                break
        else:
            data["used_ranges"] = []
    data["used_ranges"] = _range_items(data.get("used_ranges")) or []

    evidence = data.get("evidence")
    if evidence is None:
        data["evidence"] = []
    elif isinstance(evidence, dict):
        data["evidence"] = [evidence]
    elif isinstance(evidence, list):
        data["evidence"] = [
            item for item in evidence if isinstance(item, (dict, ChatEvidenceDraft))
        ]
    else:
        data["evidence"] = []

    if data.get("answer") is None:
        data["answer"] = ""
    elif not isinstance(data["answer"], str):
        data["answer"] = _text(data["answer"]) or ""
    data["answer_type"] = _answer_type(data.get("answer_type"))
    for key in ("limitations", "web_query"):
        value = data.get(key)
        data[key] = None if value is None else _text(value)
    data["web_urls"] = _urls(data.get("web_urls"))
    return data


class TimeRange(BaseModel):
    start: date
    end: date
    label: str = ""
    role: RangeRole = "primary"

    def __init__(
        self,
        start: date | str | None = None,
        end: date | str | None = None,
        label: str = "",
        role: RangeRole = "primary",
        **data: Any,
    ) -> None:
        # Plan interfaces construct ranges positionally; keep that ergonomic.
        if start is not None and end is not None:
            data.update(start=start, end=end, label=label, role=role)
        super().__init__(**data)

    @field_validator("role", mode="before")
    @classmethod
    def coerce_role(cls, value: object) -> str:
        return _role(value)

    @field_validator("label", mode="before")
    @classmethod
    def coerce_label(cls, value: object) -> str:
        return _text(value) or ""

    @model_validator(mode="after")
    def order_dates(self) -> TimeRange:
        if self.start > self.end:
            self.start, self.end = self.end, self.start
        return self


class ResolvedTime(BaseModel):
    ranges: list[TimeRange] = Field(default_factory=list)
    question_type: str = "ambiguous"
    confidence: ConfidenceLevel = "medium"
    clarify: str | None = None
    reason: str = ""

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if data.get("ranges") is None or data.get("ranges") == "":
            for key in ("range", "used_range", "used_ranges", "time_ranges"):
                if data.get(key) is not None and data.get(key) != "":
                    data["ranges"] = _range_items(data[key])
                    break
        ranges = data.get("ranges")
        if isinstance(ranges, dict):
            ranges = [ranges]
        elif not isinstance(ranges, list):
            ranges = []
        data["ranges"] = [item for item in ranges if item is not None]
        data["question_type"] = _question_type(data.get("question_type"))
        data["confidence"] = _confidence(data.get("confidence"))
        if data.get("clarify") is not None:
            data["clarify"] = _text(data["clarify"])
        if data.get("reason") is None:
            data["reason"] = ""
        return data


class TimeResolutionDraft(BaseModel):
    ranges: list[TimeRange] = Field(default_factory=list)
    question_type: str = "ambiguous"
    confidence: ConfidenceLevel = "medium"
    clarify: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if data.get("ranges") is None or data.get("ranges") == "":
            for key in ("range", "used_range", "used_ranges", "time_ranges"):
                if data.get(key) is not None and data.get(key) != "":
                    data["ranges"] = _range_items(data[key])
                    break
        ranges = data.get("ranges")
        if isinstance(ranges, dict):
            ranges = [ranges]
        elif not isinstance(ranges, list):
            ranges = []
        data["ranges"] = [item for item in ranges if item is not None]
        data["question_type"] = _question_type(data.get("question_type"))
        data["confidence"] = _confidence(data.get("confidence"))
        if data.get("clarify") is not None:
            data["clarify"] = _text(data["clarify"])
        return data


class ChatEvidenceDraft(BaseModel):
    entry_id: str = ""
    quote: str = ""
    note: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"quote": data}
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if not data.get("entry_id") and data.get("id"):
            data["entry_id"] = data["id"]
        if not data.get("quote") and data.get("text"):
            data["quote"] = data["text"]
        data["entry_id"] = _text(data.get("entry_id")) or ""
        data["quote"] = _text(data.get("quote")) or ""
        note = data.get("note")
        data["note"] = None if note is None else _text(note)
        return data


class ChatEvidence(ChatEvidenceDraft):
    entry_date: date
    entry_updated_at: datetime | None = None
    content_hash: str = ""
    entry_exists: bool = True
    entry_changed: bool = False

    @field_serializer("entry_updated_at")
    def serialize_entry_updated_at(self, value: datetime | None) -> str | None:
        return _iso_utc(value) if value is not None else None


class ChatAnswerDraft(BaseModel):
    answer_type: AnswerType = "recall"
    answer: str = ""
    evidence: list[ChatEvidenceDraft] = Field(default_factory=list)
    used_ranges: list[TimeRange] = Field(default_factory=list)
    limitations: str | None = None
    web_query: str | None = None
    web_urls: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        return _normalize_answer_payload(data)


class ChatAction(ChatAnswerDraft):
    action: Literal["tool", "answer"] = "answer"
    tool: ToolName | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def normalize_action_payload(cls, data: Any) -> Any:
        if isinstance(data, str):
            data = {"answer": data}
        if not isinstance(data, dict):
            return data
        data = _normalize_answer_payload(data)
        assert isinstance(data, dict)
        raw_action = str(data.get("action") or "").strip().lower()
        tool = data.get("tool") or data.get("tool_name") or data.get("name")
        if str(tool or "").strip() in TOOL_NAMES:
            tool = str(tool).strip()
        if raw_action in TOOL_NAMES:
            tool = tool or raw_action
            data["action"] = "tool"
        elif raw_action in _ACTION_TOOL_ALIASES:
            data["action"] = "tool"
        elif raw_action in _ACTION_ANSWER_ALIASES:
            data["action"] = "answer"
        elif not raw_action:
            data["action"] = "tool" if tool else "answer"
        else:
            data["action"] = "tool" if tool else "answer"
        if data["action"] == "tool" and not tool:
            data["action"] = "answer"
        data["tool"] = tool if data["action"] == "tool" else None
        arguments = data.get("arguments")
        if arguments is None:
            arguments = data.get("args")
        if not isinstance(arguments, dict):
            arguments = {"query": arguments} if isinstance(arguments, str) and arguments.strip() else {}
        for key in ("query", "entry_id", "limit"):
            if key in data and key not in arguments:
                arguments[key] = data[key]
        data["arguments"] = arguments
        return data

    @field_validator("arguments", mode="before")
    @classmethod
    def coerce_arguments(cls, value: object) -> dict[str, Any]:
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            return {"query": value} if value.strip() else {}
        return {}


class CardDraft(BaseModel):
    observation: str = ""
    suggestions: list[str] = Field(default_factory=list)
    evidence: list[ChatEvidenceDraft] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"observation": data}
        if not isinstance(data, dict):
            return data
        data = dict(data)
        observation = data.get("observation")
        if observation is None:
            data["observation"] = ""
        elif not isinstance(observation, str):
            data["observation"] = _text(observation) or ""
        suggestions = data.get("suggestions")
        if suggestions is None:
            data["suggestions"] = []
        elif isinstance(suggestions, str):
            data["suggestions"] = [suggestions] if suggestions.strip() else []
        elif isinstance(suggestions, list):
            cleaned: list[str] = []
            for item in suggestions:
                text = _text(item)
                if text and text.strip():
                    cleaned.append(text)
            data["suggestions"] = cleaned
        else:
            data["suggestions"] = []
        evidence = data.get("evidence")
        if evidence is None:
            data["evidence"] = []
        elif isinstance(evidence, dict):
            data["evidence"] = [evidence]
        elif isinstance(evidence, list):
            data["evidence"] = [
                item for item in evidence if isinstance(item, (dict, ChatEvidenceDraft))
            ]
        else:
            data["evidence"] = []
        return data


class WebSource(BaseModel):
    title: str = ""
    url: str = ""
    snippet: str = ""
    domain: str = ""
    published_date: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if not data.get("url") and data.get("link"):
            data["url"] = data["link"]
        for key in ("title", "url", "snippet", "domain"):
            data[key] = _text(data.get(key)) or ""
        if data.get("published_date") is not None:
            data["published_date"] = _text(data["published_date"])
        return data


class WebSearchRecord(BaseModel):
    """One web-search attempt attached to an assistant message.

    ``query`` is kept only when the query passed the diary-leak guard and was
    actually sent to the provider. Blocked / invalid queries are never stored.
    """

    query: str | None = None
    status: WebSearchStatus = "failed"
    result_count: int = Field(default=0, ge=0)


class ChatAnswer(BaseModel):
    answer_type: AnswerType = "recall"
    answer: str = ""
    evidence: list[ChatEvidence] = Field(default_factory=list)
    used_ranges: list[TimeRange] = Field(default_factory=list)
    limitations: str | None = None
    web_sources: list[WebSource] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        return _normalize_answer_payload(data)


class ChatEvent(BaseModel):
    event: EventName
    data: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if data.get("data") is None:
            data["data"] = {}
        return data


class ChatResult(BaseModel):
    message_id: str
    conversation_id: str
    answer: ChatAnswer


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str = "新回忆"
    created_at: datetime
    updated_at: datetime
    message_count: int = 0

    @field_serializer("created_at", "updated_at")
    def serialize_times(self, value: datetime) -> str:
        return _iso_utc(value)


class MessageRead(BaseModel):
    id: str
    role: str
    content: str = ""
    status: str = "complete"
    answer_type: str | None = None
    evidence: list[ChatEvidence] = Field(default_factory=list)
    used_ranges: list[TimeRange] = Field(default_factory=list)
    web_sources: list[WebSource] = Field(default_factory=list)
    web_searches: list[WebSearchRecord] | None = None
    created_at: datetime

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        return _iso_utc(value)


class RecentCardRead(BaseModel):
    id: str
    diary_revision: int
    observation: str = ""
    suggestions: list[str] = Field(default_factory=list)
    evidence: list[ChatEvidence] = Field(default_factory=list)
    range: TimeRange | None = None
    status: str = "ready"
    created_at: datetime

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        return _iso_utc(value)
