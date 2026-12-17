from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.chat.pipeline import ChatPipeline
from app.chat.prompts import build_chat_messages
from app.chat.schemas import (
    ChatAction,
    ChatEvidenceDraft,
    TimeRange,
    TimeResolutionDraft,
)
from app.core.db import SessionLocal
from app.engine import MockEngine
from app.models import Conversation, Message, RecentCard
from app.services.web_search import NullProvider, WebResult, WebSearchError
from app.telemetry import empty_usage

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
JUNE = TimeRange(date(2026, 6, 1), date(2026, 6, 30), "六月")
JULY = TimeRange(date(2026, 7, 1), date(2026, 7, 31), "七月")


def settings(budget: int = 48000) -> SimpleNamespace:
    return SimpleNamespace(
        chat_context_budget_tokens=budget,
        agent_model="deepseek-chat",
        input_cache_hit_usd_per_million=0.003,
        input_cache_miss_usd_per_million=0.15,
        output_usd_per_million=0.60,
    )


def create_conversation() -> Conversation:
    db = SessionLocal()
    try:
        conversation = Conversation(title="新回忆")
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        return conversation
    finally:
        db.close()


def new_session():
    return SessionLocal()


def create_recent_card(*, suggestions: list[str], range_json: dict) -> str:
    db = SessionLocal()
    try:
        card = RecentCard(
            diary_revision=1,
            observation="你最近有点累。",
            suggestions_json=suggestions,
            evidence_json=[],
            range_json=range_json,
        )
        db.add(card)
        db.commit()
        db.refresh(card)
        return card.id
    finally:
        db.close()


class EventCollector:
    def __init__(self) -> None:
        self.events = []

    async def __call__(self, event) -> None:
        self.events.append(event)

    @property
    def names(self) -> list[str]:
        return [event.event for event in self.events]

    def stages(self) -> list[str]:
        return [
            str(event.data.get("stage"))
            for event in self.events
            if event.event == "status"
        ]

    def data_for(self, name: str) -> list[dict]:
        return [event.data for event in self.events if event.event == name]


class FakeChatEngine:
    """Deterministic answer engine: one recall answer backed by a real entry quote."""

    engine_mode = "mock"

    def __init__(self, entry, quote: str | None = None, answer: str | None = None) -> None:
        self.entry = entry
        self.quote = quote or entry.content.split("。")[0] + "。"
        self.answer = answer or (
            "我翻了你六月的日记。六月一日那天你去社区花园参加了第一次志愿者例会，"
            "还帮忙整理了工具间。要不要从那天聊起？"
        )
        self.usage = empty_usage()
        self.calls = 0

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        self.usage["tokens_in"] += 120
        self.usage["cache_miss_tokens"] += 120
        self.usage["tokens_out"] += 30
        return ChatAction(
            action="answer",
            answer_type="recall",
            answer=self.answer,
            evidence=[ChatEvidenceDraft(entry_id=self.entry.id, quote=self.quote, note="六月一日")],
        )


class BadEvidenceEngine:
    """Always returns a non-verbatim quote, exhausting both repair attempts."""

    engine_mode = "mock"

    def __init__(self) -> None:
        self.calls = 0

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        return ChatAction(
            action="answer",
            answer_type="recall",
            answer="我记得那天你很难过。",
            evidence=[ChatEvidenceDraft(entry_id="ghost", quote="编造的一句话")],
        )


class RepairThenAnswerEngine:
    """First answer fails the gate, the repair round returns a valid one."""

    engine_mode = "mock"

    def __init__(self, entry) -> None:
        self.entry = entry
        self.calls = 0
        self.repair_seen = False

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        if not self.repair_seen and any("证据校验失败" in str(m.get("content")) for m in messages):
            self.repair_seen = True
        if self.calls == 1:
            return ChatAction(
                action="answer",
                answer_type="recall",
                answer="我记得那天你很难过。",
                evidence=[ChatEvidenceDraft(entry_id=self.entry.id, quote="不是原文的句子")],
            )
        quote = self.entry.content.split("。")[0] + "。"
        return ChatAction(
            action="answer",
            answer_type="recall",
            answer="六月一日你去了社区花园做志愿者。",
            evidence=[ChatEvidenceDraft(entry_id=self.entry.id, quote=quote)],
        )


class RepeatedDateErrorThenAnswerEngine:
    """Fails unsupported-date validation twice, then answers without the extra date."""

    engine_mode = "mock"

    def __init__(self, entry) -> None:
        self.entry = entry
        self.quote = entry.content.split("。")[0] + "。"
        self.calls = 0
        self.repair_messages: list[str] = []

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        self.repair_messages = [
            str(message.get("content") or "")
            for message in messages
            if "证据校验失败" in str(message.get("content") or "")
        ]
        if self.calls <= 2:
            return ChatAction(
                action="answer",
                answer_type="recall",
                answer="七月三日那天你坐在窗边，坐了很久。",
                evidence=[ChatEvidenceDraft(entry_id=self.entry.id, quote=self.quote)],
            )
        return ChatAction(
            action="answer",
            answer_type="recall",
            answer="六月一日那天你坐在窗边，坐了很久。",
            evidence=[ChatEvidenceDraft(entry_id=self.entry.id, quote=self.quote)],
        )


class SearchThenAnswerEngine:
    """Calls search_entries first, then cites the entry returned by the tool."""

    engine_mode = "mock"

    def __init__(self, query: str = "社区花园") -> None:
        self.query = query
        self.calls = 0
        self.observations: list[str] = []

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        if not any("TOOL_RESULT" in str(message.get("content")) for message in messages):
            return ChatAction(
                action="tool",
                tool="search_entries",
                arguments={"query": self.query, "limit": 5},
            )
        last = str(messages[-1]["content"])
        self.observations.append(last)
        payload = json.loads(last.split("TOOL_RESULT", 1)[1].strip())
        entry = payload["results"][0]
        quote = entry["content"].split("。")[0] + "。"
        return ChatAction(
            action="answer",
            answer_type="recall",
            answer="我翻到六月一日那天你去社区花园做志愿者。",
            evidence=[ChatEvidenceDraft(entry_id=entry["entry_id"], quote=quote)],
        )


class GetOutsideRangeEngine:
    """Asks for an entry outside the resolved range, then answers with an in-range one."""

    engine_mode = "mock"

    def __init__(self, outside_id: str, inside_entry) -> None:
        self.outside_id = outside_id
        self.inside_entry = inside_entry
        self.calls = 0
        self.observations: list[str] = []

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        if self.calls == 1:
            return ChatAction(
                action="tool", tool="get_entry", arguments={"entry_id": self.outside_id}
            )
        self.observations.append(str(messages[-1]["content"]))
        quote = self.inside_entry.content.split("。")[0] + "。"
        return ChatAction(
            action="answer",
            answer_type="recall",
            answer="六月一日你去了社区花园做志愿者。",
            evidence=[ChatEvidenceDraft(entry_id=self.inside_entry.id, quote=quote)],
        )


class WebThenRefuseEngine:
    """Calls web_search once, then answers with a refusal that needs no diary evidence."""

    engine_mode = "mock"

    def __init__(self, query: str, web_urls: list[str] | None = None) -> None:
        self.query = query
        self.web_urls = web_urls or []
        self.calls = 0
        self.observations: list[str] = []

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        if self.calls == 1:
            return ChatAction(
                action="tool", tool="web_search", arguments={"query": self.query}
            )
        self.observations.append(str(messages[-1]["content"]))
        return ChatAction(
            action="answer",
            answer_type="refusal",
            answer="日记里没有直接写这个，我不想替你编。",
            web_urls=self.web_urls,
        )


class AlwaysToolEngine:
    """Keeps asking for tools until the pipeline forces a final answer."""

    engine_mode = "mock"

    def __init__(self) -> None:
        self.calls = 0

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        forced = any("工具调用次数已用完" in str(message.get("content")) for message in messages)
        if forced:
            return ChatAction(
                action="answer",
                answer_type="refusal",
                answer="我没法再翻更多日记了，先聊到这里。",
            )
        return ChatAction(
            action="tool", tool="search_entries", arguments={"query": "社区花园"}
        )


class RefuseEngine:
    engine_mode = "mock"

    def __init__(self) -> None:
        self.calls = 0

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        self.calls += 1
        return ChatAction(
            action="answer",
            answer_type="refusal",
            answer="这段日记里没有找到，我不想替你编。",
        )


class ExplodingEngine:
    engine_mode = "mock"

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(ranges=[JUNE], question_type="ambiguous", confidence="low")

    async def chat_step(self, messages):
        raise RuntimeError("boom")


class CardHintEngine(FakeChatEngine):
    """Records the optional time hint and uses it as the resolved range."""

    def __init__(self, entry) -> None:
        super().__init__(entry)
        self.card_ranges: list[TimeRange | None] = []

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        self.card_ranges.append(card_range)
        ranges = [card_range] if card_range is not None else [JUNE]
        return TimeResolutionDraft(ranges=ranges, question_type="ambiguous", confidence="medium")


class ClarifyTimeEngine(FakeChatEngine):
    """Returns an empty range plus a clarification; chat_step must not be called."""

    def __init__(self, entry) -> None:
        super().__init__(entry)
        self.clarify = "你说的「那时候」是指哪一天？"

    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        self.usage["tokens_in"] += 11
        self.usage["tokens_out"] += 7
        return TimeResolutionDraft(
            ranges=[],
            question_type="ambiguous",
            confidence="low",
            clarify=self.clarify,
        )


class ClarifyWithRangeEngine(FakeChatEngine):
    async def resolve_time(self, question, coverage, previous=None, card_range=None):
        return TimeResolutionDraft(
            ranges=[JUNE],
            question_type="ambiguous",
            confidence="low",
            clarify="我先按六月找。",
        )


class RecordingProvider:
    def __init__(self, results: list[WebResult] | None = None, error: Exception | None = None):
        self.results = results or []
        self.error = error
        self.calls: list[str] = []

    async def search(self, query, max_results=5, recency="noLimit", request_id=None):
        self.calls.append(query)
        if self.error is not None:
            raise self.error
        return list(self.results)


def pipeline(engine, provider=None, budget: int = 48000) -> ChatPipeline:
    return ChatPipeline(
        SessionLocal,
        engine,
        provider or NullProvider(),
        settings(budget),
        now_fn=lambda: NOW,
    )


def message_rows(conversation_id: str) -> list[Message]:
    db = new_session()
    try:
        return list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.created_at, Message.id)
            ).all()
        )
    finally:
        db.close()


def conversation_row(conversation_id: str) -> Conversation:
    db = new_session()
    try:
        return db.get(Conversation, conversation_id)
    finally:
        db.close()


class TestChatPrompt:
    def test_prompt_is_second_person_and_forbids_diagnosis_and_cross_conversation(self):
        messages = build_chat_messages(
            "六月我在干嘛？",
            "【日记原文】\n[abc] 2026-06-01\n社区花园今天开了第一次志愿者例会。",
            [],
            None,
            allow_web=False,
        )
        system = messages[0]["content"]

        assert messages[0]["role"] == "system"
        assert "第二人称" in system
        assert "2–5" in system
        assert "诊断" in system
        assert "上次我们聊的" in system
        assert "每个会话是独立的" in system
        assert "逐字" in system
        assert '"action":"answer"' in system
        assert "search_entries" in system and "get_entry" in system
        assert "【情绪价值】" in system
        assert "亲亲" in system
        assert "已经走到这里" in system
        assert "加暖是加法" in system
        assert "120–350" in system

    def test_web_tool_is_only_offered_when_allowed(self):
        allowed = build_chat_messages("最近 AI 产品经理需要什么", "ctx", [], None, allow_web=True)
        blocked = build_chat_messages("最近 AI 产品经理需要什么", "ctx", [], None, allow_web=False)

        assert "web_search" in allowed[0]["content"]
        assert "这次联网是允许的" in allowed[0]["content"]
        assert "不要贴 URL" in allowed[0]["content"]
        assert "另起一段" in allowed[0]["content"]
        assert "不能补个人日记的空白" in allowed[0]["content"]
        assert "只能写公开主题关键词" in allowed[0]["content"]
        assert "这次联网是关闭的" in blocked[0]["content"]
        assert "联网是关闭的" in blocked[0]["content"]

    def test_prompt_renders_card_and_recent_history(self):
        card = RecentCard(
            diary_revision=3,
            observation="这两周你一直在往前推。",
            suggestions_json=["要不要从最近这篇聊起？"],
            evidence_json=[],
            range_json={},
        )
        history = [
            SimpleNamespace(role="user", content="第一句话"),
            SimpleNamespace(role="assistant", content="我在这儿。"),
            SimpleNamespace(role="user", content="六月呢？"),
        ]
        messages = build_chat_messages("六月我在干嘛？", "【日记原文】", history, card, False)
        user = messages[-1]["content"]

        assert "这两周你一直在往前推" in user
        assert "不是日记证据" in user
        assert "用户：六月呢？" in user
        assert "助手：我在这儿。" in user
        assert "【用户这次的提问】" in user
        assert user.rstrip().endswith("六月我在干嘛？")


@pytest.mark.asyncio
async def test_pipeline_persists_answer_and_emits_events(story):
    conversation = create_conversation()
    engine = FakeChatEngine(story[0])
    collector = EventCollector()

    result = await pipeline(engine).run(conversation.id, "六月我在干嘛？", False, collector)

    assert result.answer.answer_type == "recall"
    assert result.conversation_id == conversation.id
    assert collector.names[0] == "status"
    assert collector.stages()[0] == "resolving"
    assert "ranges" in collector.names
    assert any(stage == "reading" for stage in collector.stages())
    assert any(stage == "writing" for stage in collector.stages())
    evidence_events = collector.data_for("evidence")
    assert evidence_events and evidence_events[0]["items"][0]["entry_id"] == story[0].id
    assert collector.data_for("web_sources") == [{"items": []}]
    assert collector.names[-1] == "done"

    tokens = [event.data["text"] for event in collector.events if event.event == "token"]
    assert "".join(tokens) == result.answer.answer
    assert all(20 <= len(chunk) <= 40 for chunk in tokens[:-1])
    assert 1 <= len(tokens[-1]) <= 40

    rows = message_rows(conversation.id)
    assert [row.role for row in rows] == ["user", "assistant"]
    user, assistant = rows
    assert user.content == "六月我在干嘛？"
    assert assistant.id == result.message_id
    assert assistant.content == result.answer.answer
    assert assistant.answer_type == "recall"
    assert assistant.status == "complete"
    assert assistant.evidence_json[0]["entry_id"] == story[0].id
    assert assistant.evidence_json[0]["quote"] == engine.quote
    assert assistant.used_ranges_json[0]["start"] == "2026-06-01"
    assert assistant.used_ranges_json[0]["end"] == "2026-06-30"
    assert assistant.prompt_tokens == 120
    assert assistant.completion_tokens == 30
    assert assistant.cost_usd > 0
    assert assistant.card_id is None

    row = conversation_row(conversation.id)
    assert row.title == "六月我在干嘛？"
    assert row.message_count == 2
    assert row.last_message_at is not None


@pytest.mark.asyncio
async def test_pipeline_stores_used_card_id(story):
    db = new_session()
    try:
        card = RecentCard(
            diary_revision=1,
            observation="你最近有点累。",
            suggestions_json=["最近怎么样？"],
            evidence_json=[],
            range_json={},
        )
        db.add(card)
        db.commit()
        db.refresh(card)
        card_id = card.id
    finally:
        db.close()
    conversation = create_conversation()

    result = await pipeline(FakeChatEngine(story[0])).run(
        conversation.id, "六月我在干嘛？", False, EventCollector()
    )

    db = new_session()
    try:
        assert db.get(Message, result.message_id).card_id == card_id
    finally:
        db.close()


@pytest.mark.asyncio
async def test_card_suggestion_hint_requires_current_card_and_matching_text(story):
    card_id = create_recent_card(
        suggestions=["能陪我聊聊那阵子吗？"],
        range_json={
            "start": "2026-06-01",
            "end": "2026-06-30",
            "label": "最近更新",
            "role": "primary",
        },
    )
    engine = CardHintEngine(story[0])
    collector = EventCollector()

    first = create_conversation()
    result = await pipeline(engine).run(
        first.id,
        "能陪我聊聊那阵子吗？",
        False,
        collector,
        source_card_id=card_id,
    )
    assert result.answer.answer_type == "recall"
    hint = engine.card_ranges[-1]
    assert hint is not None
    assert (hint.start, hint.end) == (date(2026, 6, 1), date(2026, 6, 30))

    wrong_card = create_conversation()
    await pipeline(engine).run(
        wrong_card.id,
        "能陪我聊聊那阵子吗？",
        False,
        collector,
        source_card_id="not-the-current-card",
    )
    assert engine.card_ranges[-1] is None

    wrong_text = create_conversation()
    await pipeline(engine).run(
        wrong_text.id,
        "我刚来那会儿在干嘛？",
        False,
        collector,
        source_card_id=card_id,
    )
    assert engine.card_ranges[-1] is None


@pytest.mark.asyncio
async def test_empty_range_clarify_is_persisted_without_calling_answer_model(story):
    conversation = create_conversation()
    engine = ClarifyTimeEngine(story[0])
    collector = EventCollector()

    result = await pipeline(engine).run(
        conversation.id, "我想聊聊那时候。", False, collector
    )

    assert result.answer.answer_type == "clarify"
    assert result.answer.answer == engine.clarify
    assert engine.calls == 0
    assert collector.names == ["status", "ranges", "evidence", "web_sources", "done"]
    assert collector.stages() == ["resolving"]
    assert collector.data_for("ranges") == [{"ranges": []}]
    assert collector.data_for("evidence") == [{"items": []}]
    assert collector.data_for("web_sources") == [{"items": []}]

    rows = message_rows(conversation.id)
    assert [row.role for row in rows] == ["user", "assistant"]
    user, assistant = rows
    assert user.content == "我想聊聊那时候。"
    assert assistant.content == engine.clarify
    assert assistant.answer_type == "clarify"
    assert assistant.status == "clarify"
    assert assistant.evidence_json == []
    assert assistant.used_ranges_json == []
    assert assistant.web_searches_json == []
    assert assistant.tool_calls == 0
    assert assistant.prompt_tokens == 11
    assert assistant.completion_tokens == 7
    assert assistant.card_id is None
    assert conversation_row(conversation.id).message_count == 2


@pytest.mark.asyncio
async def test_clarify_field_with_usable_range_keeps_normal_answer(story):
    conversation = create_conversation()
    engine = ClarifyWithRangeEngine(story[0])

    result = await pipeline(engine).run(
        conversation.id, "能陪我聊聊那阵子吗？", False, EventCollector()
    )

    assert result.answer.answer_type == "recall"
    assert engine.calls == 1


@pytest.mark.asyncio
async def test_pipeline_without_diary_returns_warm_refusal():
    conversation = create_conversation()
    collector = EventCollector()

    result = await pipeline(MockEngine()).run(conversation.id, "六月我在干嘛？", False, collector)

    assert result.answer.answer_type == "refusal"
    rows = message_rows(conversation.id)
    assert [row.role for row in rows] == ["user", "assistant"]
    assert rows[1].evidence_json == []
    assert rows[1].used_ranges_json == []
    assert rows[1].status == "refused"
    assert collector.names[-1] == "done"


@pytest.mark.asyncio
async def test_invalid_evidence_triggers_repair_then_fallback(story):
    conversation = create_conversation()
    engine = BadEvidenceEngine()
    collector = EventCollector()

    result = await pipeline(engine).run(conversation.id, "六月我在干嘛？", False, collector)

    assert engine.calls == 3
    assert result.answer.answer_type == "refusal"
    assert "没有找到足够的细节" in result.answer.answer
    rows = message_rows(conversation.id)
    assistant = rows[-1]
    assert assistant.answer_type == "refusal"
    assert assistant.evidence_json == []
    assert assistant.status == "refused"
    assert assistant.used_ranges_json[0]["start"] == "2026-06-01"
    assert "error" not in collector.names


@pytest.mark.asyncio
async def test_repair_round_can_recover_a_valid_answer(story):
    conversation = create_conversation()
    engine = RepairThenAnswerEngine(story[0])
    collector = EventCollector()

    result = await pipeline(engine).run(conversation.id, "六月我在干嘛？", False, collector)

    assert engine.calls == 2
    assert engine.repair_seen is True
    assert result.answer.answer_type == "recall"
    assert message_rows(conversation.id)[-1].evidence_json


@pytest.mark.asyncio
async def test_second_repair_round_gets_specific_date_feedback_and_recovers(story):
    conversation = create_conversation()
    engine = RepeatedDateErrorThenAnswerEngine(story[0])
    collector = EventCollector()

    result = await pipeline(engine).run(conversation.id, "六月我在干嘛？", False, collector)

    assert engine.calls == 3
    assert len(engine.repair_messages) >= 2
    assert all("7月3日" in message for message in engine.repair_messages[-2:])
    assert result.answer.answer_type == "recall"
    assert message_rows(conversation.id)[-1].evidence_json


@pytest.mark.asyncio
async def test_search_entries_tool_makes_compact_hit_citable(story):
    conversation = create_conversation()
    engine = SearchThenAnswerEngine()
    collector = EventCollector()

    result = await pipeline(engine, budget=1).run(
        conversation.id, "六月我在干嘛？", False, collector
    )

    assert result.answer.answer_type == "recall"
    rows = message_rows(conversation.id)
    assistant = rows[-1]
    assert assistant.tool_calls == 1
    assert assistant.evidence_json[0]["entry_id"] == story[0].id
    assert engine.observations and "社区花园" in engine.observations[0]


@pytest.mark.asyncio
async def test_get_entry_outside_ranges_is_a_normal_observation(story):
    conversation = create_conversation()
    july = next(entry for entry in story if entry.entry_date.month == 7)
    engine = GetOutsideRangeEngine(july.id, story[0])
    collector = EventCollector()

    result = await pipeline(engine).run(conversation.id, "六月我在干嘛？", False, collector)

    assert result.answer.answer_type == "recall"
    assert "outside" in engine.observations[0]
    assert message_rows(conversation.id)[-1].tool_calls == 1


@pytest.mark.asyncio
async def test_web_search_allowed_persists_sources(story):
    conversation = create_conversation()
    url = "https://example.com/ai-pm"
    provider = RecordingProvider(
        [WebResult(title="AI 产品经理", url=url, snippet="岗位要求摘要", domain="example.com")]
    )
    engine = WebThenRefuseEngine("AI 产品经理 岗位要求", web_urls=[url])
    collector = EventCollector()

    result = await pipeline(engine, provider).run(
        conversation.id, "六月我在干嘛？", True, collector
    )

    assert result.answer.answer_type == "refusal"
    assert provider.calls == ["AI 产品经理 岗位要求"]
    assert "searching_web" in collector.stages()
    sources = collector.data_for("web_sources")[0]["items"]
    assert sources[0]["url"] == url
    assistant = message_rows(conversation.id)[-1]
    assert assistant.tool_calls == 1
    assert assistant.web_sources_json[0]["url"] == url
    assert assistant.web_searches_json == [
        {"query": "AI 产品经理 岗位要求", "status": "ok", "result_count": 1}
    ]


@pytest.mark.asyncio
async def test_web_search_no_results_is_recorded(story):
    conversation = create_conversation()
    provider = RecordingProvider([])
    engine = WebThenRefuseEngine("AI 产品经理 岗位要求")
    collector = EventCollector()

    result = await pipeline(engine, provider).run(
        conversation.id, "六月我在干嘛？", True, collector
    )

    assert result.answer.answer_type == "refusal"
    assert provider.calls == ["AI 产品经理 岗位要求"]
    assert message_rows(conversation.id)[-1].web_searches_json == [
        {"query": "AI 产品经理 岗位要求", "status": "no_results", "result_count": 0}
    ]


@pytest.mark.asyncio
async def test_web_search_unavailable_is_recorded_without_query(story):
    conversation = create_conversation()
    engine = WebThenRefuseEngine("AI 产品经理 岗位要求")
    collector = EventCollector()

    result = await pipeline(engine, None).run(
        conversation.id, "六月我在干嘛？", True, collector
    )

    assert result.answer.answer_type == "refusal"
    assert message_rows(conversation.id)[-1].web_searches_json == [
        {"query": None, "status": "unavailable", "result_count": 0}
    ]


@pytest.mark.asyncio
async def test_ordinary_answer_records_empty_web_trace(story):
    conversation = create_conversation()
    engine = FakeChatEngine(story[0])
    collector = EventCollector()

    await pipeline(engine).run(conversation.id, "六月我在干嘛？", False, collector)

    user, assistant = message_rows(conversation.id)
    assert user.web_searches_json is None
    assert assistant.web_searches_json == []


@pytest.mark.asyncio
async def test_web_search_is_blocked_when_not_allowed(story):
    conversation = create_conversation()
    provider = RecordingProvider([WebResult(title="x", url="https://example.com", snippet="y", domain="")])
    engine = WebThenRefuseEngine("AI 产品经理 岗位要求")
    collector = EventCollector()

    result = await pipeline(engine, provider).run(
        conversation.id, "六月我在干嘛？", False, collector
    )

    assert result.answer.answer_type == "refusal"
    assert provider.calls == []
    assert "联网" in engine.observations[0]
    assistant = message_rows(conversation.id)[-1]
    assert assistant.web_sources_json == []
    assert assistant.web_searches_json == [
        {"query": None, "status": "disabled", "result_count": 0}
    ]


@pytest.mark.asyncio
async def test_web_search_leaky_query_is_blocked(story):
    conversation = create_conversation()
    provider = RecordingProvider([WebResult(title="x", url="https://example.com", snippet="y", domain="")])
    engine = WebThenRefuseEngine("社区花园今天开了第一次志愿者例会")
    collector = EventCollector()

    result = await pipeline(engine, provider).run(
        conversation.id, "六月我在干嘛？", True, collector
    )

    assert result.answer.answer_type == "refusal"
    assert provider.calls == []
    assert "日记" in engine.observations[0]
    assistant = message_rows(conversation.id)[-1]
    assert assistant.web_searches_json == [
        {"query": None, "status": "blocked", "result_count": 0}
    ]
    assert "社区花园今天开了" not in json.dumps(
        assistant.web_searches_json, ensure_ascii=False
    )


@pytest.mark.asyncio
async def test_web_search_error_degrades_to_diary_only(story):
    conversation = create_conversation()
    provider = RecordingProvider(error=WebSearchError("boom"))
    engine = WebThenRefuseEngine("AI 产品经理 岗位要求")
    collector = EventCollector()

    result = await pipeline(engine, provider).run(
        conversation.id, "六月我在干嘛？", True, collector
    )

    assert result.answer.answer_type == "refusal"
    assert provider.calls
    assert "error" not in collector.names
    assistant = message_rows(conversation.id)[-1]
    assert assistant.web_sources_json == []
    assert assistant.web_searches_json == [
        {"query": "AI 产品经理 岗位要求", "status": "failed", "result_count": 0}
    ]


@pytest.mark.asyncio
async def test_tool_budget_caps_at_four_calls(story):
    conversation = create_conversation()
    engine = AlwaysToolEngine()
    collector = EventCollector()

    result = await pipeline(engine).run(conversation.id, "六月我在干嘛？", False, collector)

    assert result.answer.answer_type == "refusal"
    assert engine.calls == 6
    assert message_rows(conversation.id)[-1].tool_calls == 4


@pytest.mark.asyncio
async def test_engine_failure_emits_error_and_keeps_only_user_message(story):
    conversation = create_conversation()
    collector = EventCollector()

    with pytest.raises(RuntimeError):
        await pipeline(ExplodingEngine()).run(
            conversation.id, "六月我在干嘛？", False, collector
        )

    assert collector.names[-1] == "error"
    assert "boom" not in collector.data_for("error")[0]["message"]
    rows = message_rows(conversation.id)
    assert [row.role for row in rows] == ["user"]
    assert rows[0].content == "六月我在干嘛？"
    row = conversation_row(conversation.id)
    assert row.title == "六月我在干嘛？"
    assert row.message_count == 1


@pytest.mark.asyncio
async def test_title_truncates_first_user_message_and_never_overwrites(story):
    conversation = create_conversation()
    question = "六月我在社区花园做志愿者的时候，每天到底都在忙些什么呢？"
    engine = RefuseEngine()
    collector = EventCollector()

    await pipeline(engine).run(conversation.id, question, False, collector)
    expected = re.sub(r"\s+", " ", question).strip()[:24]
    assert conversation_row(conversation.id).title == expected

    await pipeline(engine).run(conversation.id, "那后来呢？", False, collector)
    row = conversation_row(conversation.id)
    assert row.title == expected
    assert row.message_count == 4


class StreamingFakeEngine(FakeChatEngine):
    async def stream_chat_step(self, messages, on_delta):
        action = await self.chat_step(messages)
        if action.action == "answer" and action.answer:
            for index in range(0, len(action.answer), 7):
                await on_delta(action.answer[index : index + 7])
        return action


class StreamingRepairEngine(RepairThenAnswerEngine):
    async def stream_chat_step(self, messages, on_delta):
        action = await self.chat_step(messages)
        if action.action == "answer" and action.answer:
            for index in range(0, len(action.answer), 5):
                await on_delta(action.answer[index : index + 5])
        return action


@pytest.mark.asyncio
async def test_streaming_answer_emits_draft_then_replaces_after_check(story):
    conversation = create_conversation()
    collector = EventCollector()

    result = await pipeline(StreamingFakeEngine(story[0])).run(
        conversation.id, "六月我在干嘛？", False, collector
    )

    names = collector.names
    assert names.index("draft") < names.index("token")
    assert "replace" in names
    assert "retract" not in names
    assert "checking" not in collector.stages()
    replace = collector.data_for("replace")[0]
    assert replace["text"] == result.answer.answer


@pytest.mark.asyncio
async def test_streaming_invalid_draft_is_retracted_before_repair(story):
    conversation = create_conversation()
    collector = EventCollector()

    result = await pipeline(StreamingRepairEngine(story[0])).run(
        conversation.id, "六月我在干嘛？", False, collector
    )

    names = collector.names
    assert "retract" in names
    retract_index = names.index("retract")
    replace_index = names.index("replace")
    assert retract_index < replace_index
    assert "checking" not in collector.stages()
    assert (
        collector.data_for("retract")[0]["message"]
        == "刚才那句和日记原文没对上，我重新说。"
    )
    assert collector.data_for("replace")[0]["text"] == result.answer.answer

    rows = message_rows(conversation.id)
    assert [row.role for row in rows] == ["user", "assistant"]
    assert rows[1].content == result.answer.answer
