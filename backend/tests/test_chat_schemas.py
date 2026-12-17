from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.chat.schemas import (
    CardDraft,
    ChatAction,
    ChatAnswer,
    ChatAnswerDraft,
    ChatEvent,
    ChatEvidence,
    ChatEvidenceDraft,
    ChatResult,
    ConversationRead,
    MessageRead,
    RecentCardRead,
    ResolvedTime,
    TimeRange,
    TimeResolutionDraft,
    WebSearchRecord,
    WebSource,
)
from app.core.config import Settings
from app.engine import DeepSeekEngine, MockEngine
from app.services.diary import DiaryCoverage

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def test_chat_action_normalizes_tool_and_singular_range():
    action = ChatAction.model_validate({"action": "search_entries", "arguments": {"query": "六月"}})
    assert action.action == "tool" and action.tool == "search_entries"
    action2 = ChatAction.model_validate(
        {
            "action": "answer",
            "answer": "x",
            "used_range": {"start": "2026-06-01", "end": "2026-06-30", "label": "六月"},
        }
    )
    assert action2.used_ranges[0].start.isoformat() == "2026-06-01"


def test_time_range_swaps_reversed_dates():
    r = TimeRange(start=date(2026, 6, 30), end=date(2026, 6, 1), label="六月")
    assert r.start < r.end
    assert (r.start, r.end) == (date(2026, 6, 1), date(2026, 6, 30))
    positional = TimeRange(date(2026, 6, 1), date(2026, 6, 30), "六月")
    assert positional.label == "六月" and positional.role == "primary"


def test_chat_action_infers_tool_from_bare_tool_and_args_alias():
    action = ChatAction.model_validate({"tool": "get_entry", "args": {"entry_id": "abc"}})
    assert action.action == "tool" and action.tool == "get_entry"
    assert action.arguments == {"entry_id": "abc"}

    answer = ChatAction.model_validate({"action": "final", "answer": "好"})
    assert answer.action == "answer" and answer.answer == "好"


def test_chat_action_treats_raw_string_as_answer():
    action = ChatAction.model_validate("我翻到六月的那篇了。")
    assert action.action == "answer" and action.answer == "我翻到六月的那篇了。"


def test_chat_answer_draft_normalizes_singular_range_and_tolerates_nulls():
    draft = ChatAnswerDraft.model_validate(
        {
            "answer_type": "support",
            "answer": "抱抱",
            "used_range": {"start": "2026-06-01", "end": "2026-06-30", "label": "六月"},
            "evidence": None,
            "web_urls": "https://example.com/a",
        }
    )
    assert len(draft.used_ranges) == 1
    assert draft.evidence == []
    assert draft.web_urls == ["https://example.com/a"]


def test_time_resolution_draft_accepts_single_range_and_coerces_labels():
    draft = TimeResolutionDraft.model_validate(
        {
            "range": {"start": "2026-09-01", "end": "2026-09-30", "label": "九月"},
            "confidence": "高",
            "question_type": "心情",
        }
    )
    assert draft.ranges[0].start.month == 9
    assert draft.confidence == "high"
    assert draft.question_type == "mood"

    resolved = ResolvedTime.model_validate({"ranges": [], "question_type": "ambiguous", "confidence": "low"})
    assert resolved.ranges == [] and resolved.reason == ""


def test_chat_evidence_and_read_models_serialize_json():
    updated = datetime(2026, 6, 13, 8, 0, tzinfo=timezone.utc)
    evidence = ChatEvidence(
        entry_id="e1",
        entry_date=date(2026, 6, 12),
        quote="社区旧书交换会开张了。",
        entry_updated_at=updated,
        content_hash="hash",
        entry_exists=False,
        entry_changed=True,
    )
    assert evidence.entry_exists is False and evidence.entry_changed is True
    assert ChatEvidenceDraft(entry_id="e1", quote="社区旧书交换会").note is None

    message = MessageRead(
        id="m1",
        role="assistant",
        content="翻到这段。",
        answer_type="recall",
        evidence=[evidence],
        used_ranges=[TimeRange(date(2026, 6, 1), date(2026, 6, 30), "六月")],
        web_sources=[
            WebSource(
                title="示例城市天气",
                url="https://example.com/weather",
                snippet="今天多云。",
                domain="example.com",
            )
        ],
        web_searches=[
            WebSearchRecord(
                query="示例城市 天气 公开信息", status="ok", result_count=1
            )
        ],
        created_at=NOW,
    )
    payload = message.model_dump(mode="json")
    assert payload["evidence"][0]["entry_date"] == "2026-06-12"
    assert payload["evidence"][0]["entry_updated_at"].startswith("2026-06-13T")
    assert payload["used_ranges"][0]["start"] == "2026-06-01"
    assert payload["web_sources"][0]["domain"] == "example.com"
    assert payload["web_searches"][0]["status"] == "ok"
    assert payload["web_searches"][0]["query"] == "示例城市 天气 公开信息"
    assert payload["created_at"].startswith("2026-12-06T")

    conversation = ConversationRead(id="c1", title="新回忆", created_at=NOW, updated_at=NOW)
    assert conversation.message_count == 0
    card = RecentCardRead(
        id="r1",
        diary_revision=3,
        observation="最近在适应新节奏。",
        suggestions=["今天最想说的是哪一段？"],
        evidence=[evidence],
        range=TimeRange(date(2026, 12, 1), date(2026, 12, 3), "最新一篇"),
        status="ready",
        created_at=NOW,
    )
    assert card.range is not None and card.range.start == date(2026, 12, 1)


def test_chat_event_accepts_documented_events_and_result_wraps_answer():
    event = ChatEvent(event="ranges", data={"ranges": [{"start": "2026-06-01"}]})
    assert event.model_dump()["event"] == "ranges"
    with pytest.raises(ValidationError):
        ChatEvent(event="thinking", data={})

    result = ChatResult(
        message_id="m1",
        conversation_id="c1",
        answer=ChatAnswer(answer_type="clarify", answer="你想聊哪个月？"),
    )
    assert result.answer.evidence == [] and result.answer.used_ranges == []


def test_settings_declare_chat_and_web_defaults():
    fields = Settings.model_fields
    assert fields["web_search_provider"].default == "zhipu"
    assert fields["zhipu_search_engine"].default == "search_std"
    assert fields["zhipu_search_intent"].default is False
    assert fields["zhipu_search_count"].default == 5
    assert fields["zhipu_search_content_size"].default == "medium"
    assert fields["zhipu_search_recency"].default == "noLimit"
    assert fields["chat_context_budget_tokens"].default == 48000
    assert fields["zhipu_api_key"].default is None


CONTEXT = (
    "【范围 1：2026-06-01 – 2026-06-30】\n"
    "[11111111-1111-1111-1111-111111111111] 2026-06-12\n"
    "社区旧书交换会开张了。我抱去一箱旧杂志，换回一本植物图鉴，回家一路上都在翻。\n\n"
    "[22222222-2222-2222-2222-222222222222] 2026-06-01\n"
    "社区花园今天开了第一次志愿者例会。我负责整理工具间，把洒水壶和园艺剪按大小排好，回家时手上全是泥土味。\n"
)
BODIES = {
    "11111111-1111-1111-1111-111111111111": (
        "社区旧书交换会开张了。我抱去一箱旧杂志，换回一本植物图鉴，回家一路上都在翻。"
    ),
    "22222222-2222-2222-2222-222222222222": (
        "社区花园今天开了第一次志愿者例会。我负责整理工具间，把洒水壶和园艺剪按大小排好，回家时手上全是泥土味。"
    ),
}


@pytest.mark.asyncio
async def test_mock_engine_chat_step_cites_real_quotes():
    action = await MockEngine().chat_step([{"role": "user", "content": CONTEXT}])
    assert action.action == "answer"
    assert action.answer_type == "recall"
    assert 1 <= len(action.evidence) <= 2
    for item in action.evidence:
        assert item.quote in BODIES[item.entry_id]
    assert action.used_ranges and action.used_ranges[0].start == date(2026, 6, 1)


@pytest.mark.asyncio
async def test_mock_engine_chat_step_without_context_refuses():
    action = await MockEngine().chat_step([{"role": "user", "content": "六月我在干嘛？"}])
    assert action.answer_type == "refusal"
    assert action.evidence == []


@pytest.mark.asyncio
async def test_mock_engine_resolve_time_returns_broad_draft():
    coverage = DiaryCoverage(date(2026, 6, 1), date(2026, 12, 3), 121, {"2026-06": 20})
    draft = await MockEngine().resolve_time("刚来新城市那会儿", coverage, None)
    assert len(draft.ranges) == 1
    assert (draft.ranges[0].start, draft.ranges[0].end) == (date(2026, 6, 1), date(2026, 12, 3))
    assert draft.confidence == "low"


@pytest.mark.asyncio
async def test_mock_engine_card_returns_generic_draft():
    draft = await MockEngine().card("最近日记……")
    assert isinstance(draft, CardDraft)
    assert draft.observation
    assert len(draft.suggestions) >= 2
    assert draft.evidence == []


def _response(content: str):
    return SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
    )


class _FakeCompletions:
    def __init__(self, payloads: list[str]):
        self.payloads = list(payloads)
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return _response(self.payloads.pop(0))


class _FakeClient:
    def __init__(self, payloads: list[str]):
        self.chat = SimpleNamespace(completions=_FakeCompletions(payloads))


def _deepseek_engine(payloads: list[str]) -> DeepSeekEngine:
    engine = DeepSeekEngine(Settings(_env_file=None, deepseek_api_key="test-key"))
    engine.client = _FakeClient(payloads)
    return engine


@pytest.mark.asyncio
async def test_deepseek_chat_step_parses_action_and_records_usage():
    engine = _deepseek_engine(['{"action":"answer","answer_type":"support","answer":"在的。"}'])
    action = await engine.chat_step([{"role": "user", "content": "在吗"}])
    assert action.action == "answer" and action.answer == "在的。"
    call = engine.client.chat.completions.calls[0]
    assert call["response_format"] == {"type": "json_object"}
    assert call["temperature"] == 0.3
    assert engine.usage["calls"] == 1
    assert engine.usage["tokens_in"] == 11 and engine.usage["tokens_out"] == 7


@pytest.mark.asyncio
async def test_deepseek_chat_step_retries_once_with_schema_correction():
    engine = _deepseek_engine(
        ["not json", '{"action":"search_entries","arguments":{"query":"六月"}}']
    )
    action = await engine.chat_step([{"role": "user", "content": "六月"}])
    assert action.action == "tool" and action.tool == "search_entries"
    calls = engine.client.chat.completions.calls
    assert len(calls) == 2
    retry_messages = calls[1]["messages"]
    assert retry_messages[-2]["content"] == "not json"
    assert retry_messages[-1]["role"] == "user" and "schema" in retry_messages[-1]["content"]
    assert calls[1]["temperature"] == 0
    assert engine.usage["calls"] == 2


@pytest.mark.asyncio
async def test_deepseek_card_and_resolve_time_use_json_contract():
    engine = _deepseek_engine(
        [
            '{"observation":"最近你在适应新节奏。","suggestions":["今天最想说的是哪一段？"],"evidence":[]}',
            '{"ranges":[{"start":"2026-09-01","end":"2026-09-30","label":"九月"}],'
            '"question_type":"anchor","confidence":"medium"}',
        ]
    )
    card = await engine.card("最近日记……")
    assert card.observation.startswith("最近")
    draft = await engine.resolve_time(
        "刚来新城市那会儿",
        DiaryCoverage(date(2026, 6, 1), date(2026, 12, 3), 2, {}),
        None,
    )
    assert draft.ranges[0].start == date(2026, 9, 1)
    assert draft.question_type == "anchor"
    prompts = engine.client.chat.completions.calls
    assert "日记覆盖" in prompts[1]["messages"][1]["content"]
    assert "2026-12-03" in prompts[1]["messages"][1]["content"]
