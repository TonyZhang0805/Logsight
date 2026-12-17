"""Bounded, evidence-bound chat pipeline (design §6.5).

The pipeline is intentionally deterministic around the non-deterministic part:
time-range resolution, context building, and the evidence gate are plain
functions; only "call a tool or answer" is delegated to the model, inside a
small bounded loop (4 tool calls / 75s). The model never streams directly:
an answer is validated first and only then chunked to the client.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.context import BuiltContext, build_context
from app.chat.evidence import (
    EvidenceError,
    fallback_answer,
    repair_message,
    validate_answer,
)
from app.chat.prompts import build_chat_messages
from app.chat.retrieval import get_entry as load_entry
from app.chat.retrieval import search_entries
from app.chat.schemas import (
    ChatAnswer,
    ChatEvent,
    ChatResult,
    TimeRange,
    WebSource,
)
from app.chat.time_range import resolve_time
from app.models import Conversation, Entry, Message, RecentCard, utcnow
from app.services.diary import get_coverage
from app.services.web_search import (
    MAX_QUERY_CHARS,
    NullProvider,
    WebResult,
    WebSearchError,
    WebSearchProvider,
    query_leaks_diary,
)
from app.telemetry import cost_usd, empty_usage

logger = logging.getLogger(__name__)

EventSink = Callable[[ChatEvent], Awaitable[None]]

MAX_TOOL_CALLS = 4
MAX_EVIDENCE_REPAIRS = 2
TOTAL_TIMEOUT_SECONDS = 75.0
LLM_CALL_TIMEOUT_SECONDS = 45.0
WEB_SEARCH_TIMEOUT_SECONDS = 15.0
TOKEN_CHUNK_CHARS = 30
MAX_CONTEXT_BUDGET_TOKENS = 48000
ERROR_MESSAGE = "我这边刚刚没接上，再试一次好吗？"

_SEARCH_RESULT_LIMIT = 5
_TOOL_RESULT_MAX_CHARS = 12000
_ANSWER_STATUS = {
    "recall": "complete",
    "support": "complete",
    "clarify": "clarify",
    "refusal": "refused",
}


def _status_event(stage: str, detail: str) -> ChatEvent:
    return ChatEvent(event="status", data={"stage": stage, "detail": detail})


def _ranges_payload(ranges: Sequence[TimeRange]) -> list[dict[str, Any]]:
    return [item.model_dump(mode="json") for item in ranges]


def _range_label(span: TimeRange) -> str:
    if span.label:
        return span.label
    return f"{span.start.month} 月 {span.start.day} 日到 {span.end.month} 月 {span.end.day} 日"


def _range_detail(ranges: Sequence[TimeRange], mode: str) -> str:
    if not ranges:
        return "日记里还没有内容"
    detail = "我在翻" + "、".join(_range_label(span) for span in ranges) + "的日记"
    if mode == "compact":
        detail += "，按月份抽样看"
    return detail


def _conversation_title(content: str) -> str:
    flattened = re.sub(r"\s+", " ", content or "").strip()
    return flattened[:24] or "新回忆"


def _last_used_ranges(messages: Sequence[Message]) -> list[TimeRange] | None:
    for message in reversed(messages):
        if message.role != "assistant" or not message.used_ranges_json:
            continue
        ranges: list[TimeRange] = []
        for item in message.used_ranges_json:
            try:
                ranges.append(TimeRange.model_validate(item))
            except Exception:  # noqa: BLE001 - malformed history never breaks a new turn
                continue
        if ranges:
            return ranges
    return None


def _current_card(db: Session) -> RecentCard | None:
    return db.scalar(select(RecentCard).order_by(RecentCard.diary_revision.desc()).limit(1))


def _source_card_time_hint(
    card: RecentCard | None,
    question: str,
    source_card_id: str | None,
) -> TimeRange | None:
    """Use the clicked card's range only for a real, still-current suggestion click."""
    if card is None or not source_card_id or source_card_id != card.id:
        return None
    suggestions = {str(item).strip() for item in (card.suggestions_json or [])}
    if question not in suggestions:
        return None
    try:
        return TimeRange.model_validate(card.range_json)
    except (TypeError, ValueError):
        return None


def _usage_snapshot(engine: Any) -> dict[str, int]:
    usage = getattr(engine, "usage", None)
    snapshot = empty_usage()
    if not isinstance(usage, dict):
        return snapshot
    for key in snapshot:
        try:
            snapshot[key] = int(usage.get(key, 0) or 0)
        except (TypeError, ValueError):
            snapshot[key] = 0
    return snapshot


def _usage_delta(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    return {key: max(after.get(key, 0) - before.get(key, 0), 0) for key in before}


def _turn_cost(settings: Any, delta: dict[str, int]) -> float:
    return cost_usd(
        delta,
        float(getattr(settings, "input_cache_hit_usd_per_million", 0.003)),
        float(getattr(settings, "input_cache_miss_usd_per_million", 0.15)),
        float(getattr(settings, "output_usd_per_million", 0.60)),
    )


def _token_chunks(text: str) -> list[str]:
    return [
        text[index : index + TOKEN_CHUNK_CHARS]
        for index in range(0, len(text), TOKEN_CHUNK_CHARS)
    ]


def _filter_web_sources(results: Sequence[WebResult], urls: Sequence[str]) -> list[WebSource]:
    by_url = {item.url: item for item in results}
    wanted = [url for url in urls if url in by_url]
    selected = [by_url[url] for url in dict.fromkeys(wanted)] if wanted else list(results)
    sources: list[WebSource] = []
    for item in selected:
        sources.append(
            WebSource(
                title=item.title,
                url=item.url,
                snippet=item.snippet,
                domain=item.domain,
                published_date=item.published_date,
            )
        )
    return sources


class _ChatTools:
    """Read-only tools bound to one turn: range-scoped diary plus guarded web search."""

    def __init__(
        self,
        db: Session,
        ranges: Sequence[TimeRange],
        entries_by_id: dict[str, Entry],
        seen_ids: set[str],
        provider: WebSearchProvider,
        allow_web: bool,
    ) -> None:
        self.db = db
        self.ranges = list(ranges)
        self.entries_by_id = entries_by_id
        self.seen_ids = seen_ids
        self.provider = provider
        self.allow_web = allow_web
        self.web_enabled = allow_web and not isinstance(provider, NullProvider)
        self.web_results: list[WebResult] = []
        self.web_searches: list[dict[str, Any]] = []

    def _record_web(
        self, query: str | None, status: str, result_count: int = 0
    ) -> None:
        self.web_searches.append(
            {"query": query, "status": status, "result_count": max(result_count, 0)}
        )

    def _remember(self, entry: Entry) -> None:
        self.entries_by_id[entry.id] = entry
        self.seen_ids.add(entry.id)

    def _in_ranges(self, entry: Entry) -> bool:
        return any(span.start <= entry.entry_date <= span.end for span in self.ranges)

    def _search_entries(self, arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return {"error": "query is required"}
        if not self.ranges:
            return {"error": "这次没有可用的时间范围，不能检索日记"}
        try:
            limit = max(1, min(int(arguments.get("limit", _SEARCH_RESULT_LIMIT)), _SEARCH_RESULT_LIMIT))
        except (TypeError, ValueError):
            limit = _SEARCH_RESULT_LIMIT
        entries = search_entries(self.db, query, self.ranges, limit=limit)
        for entry in entries:
            self._remember(entry)
        return {
            "results": [
                {
                    "entry_id": entry.id,
                    "date": entry.entry_date.isoformat(),
                    "content": entry.content,
                }
                for entry in entries
            ]
        }

    def _get_entry(self, arguments: dict[str, Any]) -> dict[str, Any]:
        entry = load_entry(self.db, str(arguments.get("entry_id") or ""))
        if entry is None:
            return {"error": "entry not found"}
        if not self._in_ranges(entry):
            return {"error": "entry is outside this turn's time ranges"}
        self._remember(entry)
        return {
            "entry_id": entry.id,
            "date": entry.entry_date.isoformat(),
            "content": entry.content,
        }

    async def _web_search(self, arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments.get("query") or "").strip()
        if not self.allow_web:
            self._record_web(None, "disabled")
            return {"error": "这次联网已关闭，不能搜索网页；请只依据日记回答。"}
        if not self.web_enabled:
            self._record_web(None, "unavailable")
            return {"error": "这次没有可用的联网搜索，请只依据日记回答。"}
        if not query:
            self._record_web(None, "invalid")
            return {"error": "query is required"}
        if len(query) > MAX_QUERY_CHARS:
            self._record_web(None, "invalid")
            return {"error": f"query 不能超过 {MAX_QUERY_CHARS} 字，请改写得更短。"}
        if query_leaks_diary(query, list(self.entries_by_id.values())):
            self._record_web(None, "blocked")
            return {
                "error": (
                    "query 和日记原文有重叠，不能发出去；"
                    "请改写成不含日记内容、姓名或日期的公开信息关键词。"
                )
            }
        try:
            results = await asyncio.wait_for(
                self.provider.search(query, max_results=_SEARCH_RESULT_LIMIT),
                timeout=WEB_SEARCH_TIMEOUT_SECONDS,
            )
        except (WebSearchError, TimeoutError) as exc:
            logger.info("web search degraded: %s", type(exc).__name__)
            self._record_web(query, "failed")
            return {"error": "联网搜索失败，这次先只用日记回答。"}
        except Exception as exc:  # noqa: BLE001 - a broken provider must not fail the turn
            logger.info("web search provider error: %s", type(exc).__name__)
            self._record_web(query, "failed")
            return {"error": "联网搜索失败，这次先只用日记回答。"}
        self._record_web(query, "ok" if results else "no_results", len(results))
        for item in results:
            if all(existing.url != item.url for existing in self.web_results):
                self.web_results.append(item)
        return {
            "query": query,
            "results": [
                {
                    "title": item.title,
                    "url": item.url,
                    "snippet": item.snippet,
                    "domain": item.domain,
                }
                for item in results
            ],
        }

    async def run(self, tool: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        try:
            if tool == "search_entries":
                return self._search_entries(args)
            if tool == "get_entry":
                return self._get_entry(args)
            if tool == "web_search":
                return await self._web_search(args)
        except Exception as exc:  # noqa: BLE001 - tool failure is a normal observation
            logger.info("chat tool failed: %s %s", tool, type(exc).__name__)
            return {"error": f"tool failed: {type(exc).__name__}"}
        return {"error": f"unknown tool: {tool}"}


class ChatPipeline:
    """Run one user turn end to end and emit SSE-shaped events."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        engine: Any,
        web_provider: WebSearchProvider,
        settings: Any,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.engine = engine
        self.web_provider = web_provider
        self.settings = settings
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    async def run(
        self,
        conversation_id: str,
        content: str,
        allow_web: bool,
        emit: EventSink,
        *,
        source_card_id: str | None = None,
    ) -> ChatResult:
        db = self.session_factory()
        try:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None:
                raise ValueError("conversation not found")
            question = (content or "").strip()
            if not question:
                raise ValueError("message content is empty")

            prior = list(
                db.scalars(
                    select(Message)
                    .where(Message.conversation_id == conversation_id)
                    .order_by(Message.created_at, Message.id)
                ).all()
            )
            if not any(message.role == "user" for message in prior):
                conversation.title = _conversation_title(question)
            db.add(Message(conversation_id=conversation_id, role="user", content=question))
            conversation.message_count = len(prior) + 1
            conversation.last_message_at = utcnow()
            conversation.updated_at = utcnow()
            db.commit()

            now = self.now_fn()
            await emit(_status_event("resolving", "我在看该翻哪段日记"))

            usage_before = _usage_snapshot(self.engine)
            coverage = get_coverage(db)
            card = _current_card(db)
            card_range = _source_card_time_hint(card, question, source_card_id)
            resolved = await resolve_time(
                question,
                coverage,
                _last_used_ranges(prior),
                self.engine,
                now=now,
                card_range=card_range,
            )
            await emit(
                ChatEvent(event="ranges", data={"ranges": _ranges_payload(resolved.ranges)})
            )

            clarify = (resolved.clarify or "").strip()
            if clarify and not resolved.ranges:
                return await self._finish_answer(
                    db=db,
                    conversation=conversation,
                    prior_count=len(prior),
                    answer=ChatAnswer(answer_type="clarify", answer=clarify),
                    card_id=card.id if card is not None else None,
                    tool_calls=0,
                    web_sources=[],
                    web_searches=[],
                    usage_before=usage_before,
                    emit=emit,
                )

            budget = int(
                getattr(self.settings, "chat_context_budget_tokens", MAX_CONTEXT_BUDGET_TOKENS)
                or MAX_CONTEXT_BUDGET_TOKENS
            )
            built: BuiltContext = build_context(
                db, resolved.ranges, question, None, None, budget
            )
            await emit(_status_event("reading", _range_detail(resolved.ranges, built.mode)))

            messages = build_chat_messages(question, built.text, prior, card, allow_web)
            tools = _ChatTools(
                db,
                resolved.ranges,
                {entry.id: entry for entry in built.entries},
                set(built.seen_ids),
                self.web_provider,
                allow_web,
            )
            await emit(_status_event("writing", "我在想怎么说"))
            answer, tool_calls, web_sources = await self._agent_loop(
                messages, tools, resolved.ranges, emit, now, question
            )

            return await self._finish_answer(
                db=db,
                conversation=conversation,
                prior_count=len(prior),
                answer=answer,
                card_id=card.id if card is not None else None,
                tool_calls=tool_calls,
                web_sources=web_sources,
                web_searches=list(tools.web_searches),
                usage_before=usage_before,
                emit=emit,
            )
        except asyncio.CancelledError:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            logger.info("chat pipeline failed: %s %s", type(exc).__name__, conversation_id)
            with contextlib.suppress(Exception):  # the client may already be gone
                await emit(ChatEvent(event="error", data={"message": ERROR_MESSAGE}))
            raise
        finally:
            db.close()

    async def _finish_answer(
        self,
        *,
        db: Session,
        conversation: Conversation,
        prior_count: int,
        answer: ChatAnswer,
        card_id: str | None,
        tool_calls: int,
        web_sources: Sequence[WebSource],
        web_searches: list[Any],
        usage_before: dict[str, int],
        emit: EventSink,
    ) -> ChatResult:
        delta = _usage_delta(usage_before, _usage_snapshot(self.engine))
        cost = _turn_cost(self.settings, delta)
        assistant = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=answer.answer,
            status=_ANSWER_STATUS.get(answer.answer_type, "complete"),
            answer_type=answer.answer_type,
            evidence_json=[item.model_dump(mode="json") for item in answer.evidence],
            used_ranges_json=[item.model_dump(mode="json") for item in answer.used_ranges],
            web_sources_json=[item.model_dump(mode="json") for item in web_sources],
            web_searches_json=list(web_searches),
            card_id=card_id,
            tool_calls=tool_calls,
            prompt_tokens=delta["tokens_in"],
            completion_tokens=delta["tokens_out"],
            cost_usd=cost,
        )
        db.add(assistant)
        conversation.message_count = prior_count + 2
        conversation.last_message_at = utcnow()
        conversation.updated_at = utcnow()
        db.commit()

        await emit(
            ChatEvent(
                event="evidence",
                data={"items": [item.model_dump(mode="json") for item in answer.evidence]},
            )
        )
        await emit(
            ChatEvent(
                event="web_sources",
                data={"items": [item.model_dump(mode="json") for item in web_sources]},
            )
        )
        await emit(
            ChatEvent(
                event="done",
                data={
                    "message_id": assistant.id,
                    "conversation_id": conversation.id,
                    "title": conversation.title,
                },
            )
        )
        return ChatResult(
            message_id=assistant.id,
            conversation_id=conversation.id,
            answer=answer,
        )

    async def _retract(self, emit: EventSink) -> None:
        await emit(
            ChatEvent(
                event="retract",
                data={"message": "刚才那句没通过核对，我收回重说。"},
            )
        )

    async def _replace(self, emit: EventSink, text: str) -> None:
        await emit(ChatEvent(event="replace", data={"text": text}))

    async def _stream_step(
        self,
        messages: list[dict[str, str]],
        emit: EventSink,
    ) -> tuple[Any, str]:
        draft = ""
        started = False

        async def on_delta(text: str) -> None:
            nonlocal draft, started
            if not text:
                return
            if not started:
                started = True
                await emit(ChatEvent(event="draft", data={"state": "start"}))
            draft += text
            await emit(ChatEvent(event="token", data={"text": text, "draft": True}))

        streamer = getattr(self.engine, "stream_chat_step", None)
        if callable(streamer):
            action = await streamer(messages, on_delta)
        else:
            action = await self.engine.chat_step(messages)
            if action.action == "answer" and action.answer:
                for chunk in _token_chunks(action.answer):
                    await on_delta(chunk)
        return action, draft

    async def _fallback(
        self,
        ranges: Sequence[TimeRange],
        tools: _ChatTools,
        emit: EventSink,
        draft: str,
        tool_calls: int,
    ) -> tuple[ChatAnswer, int, list[WebSource]]:
        if draft:
            await self._retract(emit)
        answer = fallback_answer(ranges)
        await self._replace(emit, answer.answer)
        return answer, tool_calls, _filter_web_sources(tools.web_results, [])

    async def _agent_loop(
        self,
        messages: list[dict[str, str]],
        tools: _ChatTools,
        ranges: Sequence[TimeRange],
        emit: EventSink,
        now: datetime,
        question: str = "",
    ) -> tuple[ChatAnswer, int, list[WebSource]]:
        tool_calls = 0
        forced = False
        async with asyncio.timeout(TOTAL_TIMEOUT_SECONDS):
            while True:
                action, draft = await asyncio.wait_for(
                    self._stream_step(messages, emit), timeout=LLM_CALL_TIMEOUT_SECONDS
                )
                if action.action == "tool" and action.tool:
                    if draft:
                        await self._retract(emit)
                    if tool_calls >= MAX_TOOL_CALLS:
                        if forced:
                            return await self._fallback(
                                ranges, tools, emit, draft, tool_calls
                            )
                        forced = True
                        messages.append(
                            {"role": "assistant", "content": action.model_dump_json()}
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    f"工具调用次数已用完（最多 {MAX_TOOL_CALLS} 次），"
                                    "请现在就基于已有日记证据输出 action=answer 的 JSON。"
                                ),
                            }
                        )
                        continue
                    tool_calls += 1
                    if action.tool == "web_search":
                        await emit(_status_event("searching_web", "我在联网查公开资料"))
                    observation = await tools.run(action.tool, action.arguments)
                    messages.append(
                        {"role": "assistant", "content": action.model_dump_json()}
                    )
                    payload = json.dumps(observation, ensure_ascii=False)[:_TOOL_RESULT_MAX_CHARS]
                    messages.append(
                        {"role": "user", "content": f"TOOL_RESULT {payload}"}
                    )
                    continue
                attempts = 0
                current_action = action
                current_draft = draft
                while True:
                    await emit(_status_event("checking", "我在核对这句话"))
                    try:
                        answer = validate_answer(
                            current_action,
                            tools.entries_by_id,
                            tools.seen_ids,
                            ranges,
                            now,
                            question,
                        )
                    except EvidenceError as exc:
                        attempts += 1
                        phase = "first" if attempts == 1 else f"repair-{attempts - 1}"
                        if attempts > MAX_EVIDENCE_REPAIRS:
                            logger.info(
                                "chat evidence rejected: phase=%s reason=%s fallback=refusal",
                                phase,
                                exc.reason,
                            )
                            return await self._fallback(
                                ranges, tools, emit, current_draft, tool_calls
                            )
                        logger.info(
                            "chat evidence rejected: phase=%s reason=%s",
                            phase,
                            exc.reason,
                        )
                        if current_draft:
                            await self._retract(emit)
                        messages.append(
                            {
                                "role": "assistant",
                                "content": current_action.model_dump_json(),
                            }
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": repair_message(exc.reason, exc.detail),
                            }
                        )
                        current_action, current_draft = await asyncio.wait_for(
                            self._stream_step(messages, emit),
                            timeout=LLM_CALL_TIMEOUT_SECONDS,
                        )
                        if current_action.action != "answer":
                            return await self._fallback(
                                ranges, tools, emit, current_draft, tool_calls
                            )
                        continue
                    else:
                        draft = current_draft
                        web_sources = _filter_web_sources(
                            tools.web_results, current_action.web_urls
                        )
                        break
                if not answer.answer.strip():
                    return await self._fallback(ranges, tools, emit, draft, tool_calls)
                await self._replace(emit, answer.answer)
                return answer, tool_calls, web_sources
