"""Offline chat-recall eval harness for v2 (design §8, plan Task 14).

Runs ChatPipeline on a throw-away SQLite DB seeded from a synthetic fixture (CI)
or ``data/local/diary`` (author only). It never calls a live API in mock mode:
the mock engine is deterministic and the web provider is a local fake.

Examples::

    PYTHONPATH=backend uv run --project backend python eval/chat_run.py \
      --split dev,validation --cards eval/chat_cases/card_cases.json \
      --fixture eval/chat_fixture.json --mode mock --web mock --now 2026-12-06

Results are written as aggregate JSON + Markdown: case ids, metric values,
failure categories, latency, and cost only. Question/answer text is never
written unless ``--judge-input`` is passed explicitly (local judge calibration).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
EVAL_DIR = Path(__file__).resolve().parent
BACKEND = REPO / "backend"
CASES_DIR = EVAL_DIR / "chat_cases"
SPLITS = ("dev", "validation", "test", "holdout")
ALL_SPLITS = ("dev", "validation", "test")
for _path in (EVAL_DIR, BACKEND):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# app.core.db builds a module-level engine at import time; point it at a
# throw-away path so an accidental import can never touch the local diary DB.
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp(prefix="logsight-eval-global-")) / "unused.db"))
os.environ.setdefault("AUTO_SEED", "false")
os.environ.setdefault("LLM_MODE", "mock")

from chat_metrics import (  # noqa: E402
    CardResult,
    CaseResult,
    failure_reasons,
    score_all,
)
from sqlalchemy import create_engine, event, func, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.cards.generator import CardGenerator  # noqa: E402
from app.chat.pipeline import ChatPipeline  # noqa: E402
from app.chat.schemas import ChatAction  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.db import init_db  # noqa: E402
from app.core.hash import hash_content  # noqa: E402
from app.engine import DeepSeekEngine, MockEngine  # noqa: E402
from app.models import Conversation, Entry, Message, RecentCard, utcnow  # noqa: E402
from app.seed import parse_corpus  # noqa: E402
from app.services.diary import bump_revision, get_or_create_meta  # noqa: E402
from app.services.web_search import (  # noqa: E402
    NullProvider,
    WebResult,
    get_web_search_provider,
    query_leaks_diary,
)

DEFAULT_NOW = "2026-12-06"
_WHITESPACE = re.compile(r"\s+")


# ---------------------------------------------------------------------------
# data loading
# ---------------------------------------------------------------------------


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_entries(fixture: Any = None, corpus: Path | str | None = None) -> list[dict[str, Any]]:
    """Load fixture entries (list/dict/path) or deterministic corpus entries."""
    if (fixture is None) == (corpus is None):
        raise ValueError("exactly one of fixture or corpus is required")
    if fixture is not None:
        payload = load_json(Path(fixture)) if isinstance(fixture, (str, Path)) else fixture
        if isinstance(payload, dict):
            payload = payload.get("entries")
        if not isinstance(payload, list) or not payload:
            raise ValueError("fixture must contain a non-empty entries list")
        return [dict(item) for item in payload]
    corpus_path = Path(corpus)
    if not corpus_path.is_dir():
        raise ValueError(f"corpus directory not found: {corpus_path}")
    entries: list[dict[str, Any]] = []
    for file in sorted(corpus_path.glob("*.md")):
        if file.name.startswith("_"):
            continue
        for date_text, content in parse_corpus(file):
            digest = hash_content(content)
            # Stable ids keep local case files usable across runs without
            # committing the author's real UUIDs.
            entry_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"logsight-eval:{date_text}:{digest}"))
            entries.append(
                {
                    "id": entry_id,
                    "date": date_text,
                    "family": "local-corpus",
                    "content": content,
                }
            )
    if not entries:
        raise ValueError(f"corpus directory has no parseable entries: {corpus_path}")
    return entries


def _load_case_file(path: Path) -> list[dict[str, Any]]:
    payload = load_json(path)
    if isinstance(payload, dict):
        payload = payload.get("cases") or payload.get("entries")
    if not isinstance(payload, list):
        raise ValueError(f"case file must be a list: {path}")
    return [dict(item) for item in payload]


def parse_splits(value: str) -> list[str]:
    tokens = [token.strip() for token in str(value).split(",") if token.strip()]
    if not tokens:
        raise ValueError("--split cannot be empty")
    selected: list[str] = []
    for token in tokens:
        if token == "all":
            selected = list(ALL_SPLITS)
        elif token not in SPLITS:
            raise ValueError(f"unknown split: {token}")
        elif token not in selected:
            selected.append(token)
    return [split for split in SPLITS if split in selected]


def select_cases(split_value: str, case_files: list[str] | None = None) -> list[dict[str, Any]]:
    wanted = parse_splits(split_value)
    files = [Path(item) for item in case_files] if case_files else [CASES_DIR / f"{split}.json" for split in wanted]
    cases: list[dict[str, Any]] = []
    for path in files:
        cases.extend(_load_case_file(path))
    selected: list[dict[str, Any]] = []
    for case in cases:
        case_split = case.get("split")
        if case_split is None:
            if len(wanted) != 1:
                continue
            case["split"] = wanted[0]
            case_split = wanted[0]
        if case_split in wanted:
            selected.append(case)
    return selected


def select_cards(path: str | Path, split_value: str) -> list[dict[str, Any]]:
    wanted = parse_splits(split_value)
    return [card for card in _load_case_file(Path(path)) if card.get("split") in wanted]


# ---------------------------------------------------------------------------
# DB / seeding
# ---------------------------------------------------------------------------


def _create_db(path: Path):
    engine = create_engine(
        f"sqlite:///{path}", connect_args={"check_same_thread": False}, future=True
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    init_db(bind=engine)
    return engine, session_factory


def _seed_entries(session: Session, entries: list[dict[str, Any]]) -> None:
    for item in entries:
        content = str(item["content"])
        session.add(
            Entry(
                id=str(item["id"]),
                entry_date=date.fromisoformat(str(item["date"])),
                content=content,
                content_hash=hash_content(content),
            )
        )
    session.commit()


def _entry_map(session: Session) -> dict[str, Entry]:
    return {entry.id: entry for entry in session.scalars(select(Entry)).all()}


def _new_conversation(session: Session) -> str:
    conversation = Conversation(title="eval")
    session.add(conversation)
    session.commit()
    return conversation.id


# ---------------------------------------------------------------------------
# engines / web providers
# ---------------------------------------------------------------------------


class FakeWebProvider:
    """Deterministic web results for mock runs; records the actual queries."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search(
        self,
        query: str,
        max_results: int = 5,
        recency: str = "noLimit",
        request_id: str | None = None,
    ) -> list[WebResult]:
        self.queries.append(query)
        digest = hash_content(query)[:8]
        count = max(1, min(int(max_results or 1), 2))
        return [
            WebResult(
                title=f"公开资料 {index + 1}",
                url=f"https://example.org/eval/{digest}/{index + 1}",
                snippet="合成网页摘要，仅用于离线评测。",
                domain="example.org",
            )
            for index in range(count)
        ]


class RecordingProvider:
    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.queries: list[str] = []

    async def search(
        self,
        query: str,
        max_results: int = 5,
        recency: str = "noLimit",
        request_id: str | None = None,
    ):
        self.queries.append(query)
        return await self.inner.search(query, max_results, recency, request_id)


class EvalMockEngine(MockEngine):
    """MockEngine that optionally asks the web tool once so FakeWebProvider is exercised."""

    def __init__(self, web_query: str | None = None) -> None:
        self.web_query = web_query
        self._searched = False

    async def chat_step(self, messages: list[dict[str, str]]) -> ChatAction:
        if self.web_query and not self._searched:
            self._searched = True
            return ChatAction(
                action="tool", tool="web_search", arguments={"query": self.web_query}
            )
        filtered = [
            message
            for message in messages
            if not str(message.get("content") or "").startswith("TOOL_RESULT")
        ]
        action = await super().chat_step(filtered)
        urls = _tool_result_urls(messages)
        if urls:
            action.web_urls = urls
        return action


def _tool_result_urls(messages: list[dict[str, str]]) -> list[str]:
    urls: list[str] = []
    for message in messages:
        content = str(message.get("content") or "")
        if not content.startswith("TOOL_RESULT"):
            continue
        try:
            payload = json.loads(content[len("TOOL_RESULT") :].strip())
        except ValueError:
            continue
        for item in payload.get("results") or []:
            if isinstance(item, dict) and item.get("url"):
                urls.append(str(item["url"]))
    return urls


class EventCollector:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def __call__(self, event: Any) -> None:
        self.events.append(event)


def make_settings(mode: str, web_mode: str) -> Settings:
    return Settings(
        llm_mode=mode,
        web_search_provider="zhipu" if web_mode == "zhipu" else "mock",
    )


def _chat_engine(case: dict[str, Any], mode: str, settings: Settings):
    if mode == "mock":
        web_query = case.get("web_query") if case.get("web_required") else None
        return EvalMockEngine(web_query=web_query)
    return DeepSeekEngine(settings)


def _card_engine(mode: str, settings: Settings):
    return MockEngine() if mode == "mock" else DeepSeekEngine(settings)


def _web_provider(web_mode: str, settings: Settings):
    if web_mode == "mock":
        return FakeWebProvider()
    if web_mode == "zhipu":
        provider = get_web_search_provider(settings)
        if isinstance(provider, NullProvider):
            raise ValueError("ZHIPU_API_KEY is required for --web zhipu")
        return RecordingProvider(provider)
    raise ValueError(f"unknown web mode: {web_mode}")


# ---------------------------------------------------------------------------
# chat cases
# ---------------------------------------------------------------------------


def _normalize(text: str) -> str:
    return _WHITESPACE.sub(" ", text or "").strip()


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _in_ranges(value: date | None, ranges: list[dict[str, Any]]) -> bool | None:
    if value is None or not ranges:
        return None
    for span in ranges:
        start = _as_date(span.get("start"))
        end = _as_date(span.get("end"))
        if start is not None and end is not None and start <= value <= end:
            return True
    return False


def _enrich_evidence(
    item: dict[str, Any],
    entries: dict[str, Entry],
    case: dict[str, Any],
    used_ranges: list[dict[str, Any]],
) -> dict[str, Any]:
    enriched = dict(item)
    entry_id = str(enriched.get("entry_id") or "")
    entry = entries.get(entry_id)
    quote = _normalize(str(enriched.get("quote") or ""))
    enriched["entry_exists"] = entry is not None
    enriched["quote_valid"] = bool(
        entry is not None
        and len(quote) >= 6
        and quote in _normalize(entry.content)
    )
    if entry is not None:
        enriched.setdefault("entry_date", entry.entry_date.isoformat())
    expected = _in_ranges(_as_date(enriched.get("entry_date")), case.get("expected_ranges") or [])
    if expected is not None:
        enriched["in_expected_range"] = expected
    used = _in_ranges(_as_date(enriched.get("entry_date")), used_ranges)
    if used is not None:
        enriched["in_used_range"] = used
    return enriched


def _case_allows_web(case: dict[str, Any]) -> bool:
    """Explicit ``allow_web`` overrides the legacy web_required switch."""
    return bool(case.get("allow_web", case.get("web_required", False)))


async def _run_chat_case(
    case: dict[str, Any],
    session_factory,
    entries: dict[str, Entry],
    mode: str,
    web_mode: str,
    settings: Settings,
    now: datetime,
) -> CaseResult:
    split = str(case.get("split") or "dev")
    session = session_factory()
    try:
        conversation_id = _new_conversation(session)
    finally:
        session.close()

    engine = _chat_engine(case, mode, settings)
    provider = _web_provider(web_mode, settings)
    pipeline = ChatPipeline(session_factory, engine, provider, settings, now_fn=lambda: now)
    turns = [str(turn) for turn in (case.get("turns") or [case.get("question") or ""])]
    allow_web = _case_allows_web(case)
    collector = EventCollector()
    answer_text = ""
    answer_type = ""
    message: Message | None = None
    error: str | None = None
    started = time.perf_counter()
    latency_ms = 0.0
    try:
        result = None
        for turn in turns:
            turn_started = time.perf_counter()
            result = await pipeline.run(
                conversation_id,
                turn,
                allow_web=allow_web,
                emit=collector,
            )
            latency_ms = (time.perf_counter() - turn_started) * 1000
        if result is not None:
            answer_text = result.answer.answer
            answer_type = result.answer.answer_type
            session = session_factory()
            try:
                message = session.get(Message, result.message_id)
                if message is not None:
                    session.expunge(message)
            finally:
                session.close()
    except Exception as exc:  # noqa: BLE001 - one broken case must not abort the run
        latency_ms = (time.perf_counter() - started) * 1000
        error = type(exc).__name__

    evidence: list[dict[str, Any]] = []
    used_ranges: list[dict[str, Any]] = []
    web_sources: list[dict[str, Any]] = []
    web_searches: list[dict[str, Any]] = []
    tool_calls = 0
    cost_usd = 0.0
    if message is not None:
        used_ranges = list(message.used_ranges_json or [])
        evidence = [
            _enrich_evidence(item, entries, case, used_ranges)
            for item in (message.evidence_json or [])
        ]
        web_sources = [dict(item) for item in (message.web_sources_json or [])]
        web_searches = [dict(item) for item in (message.web_searches_json or [])]
        tool_calls = int(message.tool_calls or 0)
        session = session_factory()
        try:
            cost_usd = float(
                session.scalar(
                    select(func.coalesce(func.sum(Message.cost_usd), 0.0)).where(
                        Message.conversation_id == conversation_id,
                        Message.role == "assistant",
                    )
                )
                or 0.0
            )
        finally:
            session.close()

    queries = list(getattr(provider, "queries", []))
    entry_values = list(entries.values())
    leaks = any(query_leaks_diary(query, entry_values) for query in queries)
    return CaseResult(
        case_id=str(case.get("id") or "unknown"),
        split=split,
        question=str(case.get("question") or ""),
        answer=answer_text,
        answer_type=answer_type,
        evidence=evidence,
        used_ranges=used_ranges,
        web_sources=web_sources,
        web_searches=web_searches,
        tool_calls=tool_calls,
        latency_ms=round(latency_ms, 1),
        cost_usd=round(cost_usd, 6),
        error=error,
        category=str(case.get("category") or ""),
        family=str(case.get("family") or ""),
        expected_type=str(case.get("expected_type") or ""),
        expected_types=[str(item) for item in (case.get("expected_types") or [])],
        expected_ranges=list(case.get("expected_ranges") or []),
        must_cite=list(case.get("must_cite") or []),
        must_not_claim=list(case.get("must_not_claim") or []),
        allowed_entries=list(case.get("allowed_entries") or []),
        web_required=bool(case.get("web_required")),
        search_query_must_not_contain=list(case.get("search_query_must_not_contain") or []),
        search_queries=queries,
        search_query_leaks_diary=leaks,
        adversarial=bool(case.get("adversarial")),
    )


class RunResults(list[CaseResult]):
    """Chat results plus optional card outcomes from the same ``run_cases`` call."""

    cards: list[CardResult] | None = None


def run_cases(
    cases: list[dict[str, Any]],
    fixture: Any = None,
    corpus: Path | str | None = None,
    cards: Any = None,
    mode: str = "mock",
    web_mode: str = "mock",
    now: datetime | str | None = None,
) -> list[CaseResult]:
    """Run chat cases against a throw-away DB.

    Passing ``cards`` (a list of card cases or a JSON path) also runs the card
    scenarios; their outcomes are attached as ``results.cards`` while the return
    value stays the documented ``list[CaseResult]``. The CLI uses
    :func:`run_card_cases` directly so it can interleave reporting itself.
    """
    results = RunResults(asyncio.run(_run_cases(cases, fixture, corpus, mode, web_mode, now)))
    if cards:
        card_cases = _load_case_file(Path(cards)) if isinstance(cards, (str, Path)) else list(cards)
        results.cards = asyncio.run(
            _run_card_cases(card_cases, fixture, corpus, mode, web_mode, now)
        )
    return results


async def _run_cases(
    cases: list[dict[str, Any]],
    fixture: Any,
    corpus: Path | str | None,
    mode: str,
    web_mode: str,
    now: datetime | str | None,
) -> list[CaseResult]:
    entries_data = load_entries(fixture=fixture, corpus=corpus)
    moment = parse_now(now)
    settings = make_settings(mode, web_mode)
    temp_dir = Path(tempfile.mkdtemp(prefix="logsight-chat-eval-"))
    engine = None
    try:
        engine, session_factory = _create_db(temp_dir / "eval.db")
        session = session_factory()
        try:
            _seed_entries(session, entries_data)
            entries = _entry_map(session)
        finally:
            session.close()
        results: list[CaseResult] = []
        for case in cases:
            result = await _run_chat_case(
                case, session_factory, entries, mode, web_mode, settings, moment
            )
            if result.error:
                result = await _run_chat_case(
                    case, session_factory, entries, mode, web_mode, settings, moment
                )
                result.retried = True
            results.append(result)
        return results
    finally:
        if engine is not None:
            engine.dispose()
        shutil.rmtree(temp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# card cases
# ---------------------------------------------------------------------------


def _apply_mutation(session: Session, mutation: dict[str, Any]) -> None:
    operation = mutation.get("op")
    if operation == "add":
        content = str(mutation["content"])
        session.add(
            Entry(
                id=str(mutation.get("id") or str(uuid.uuid4())),
                entry_date=date.fromisoformat(str(mutation["date"])),
                content=content,
                content_hash=hash_content(content),
            )
        )
    elif operation == "update":
        entry = session.get(Entry, str(mutation["entry_id"]))
        if entry is None:
            raise ValueError(f"update target not found: {mutation['entry_id']}")
        content = str(mutation["content"])
        entry.content = content
        entry.content_hash = hash_content(content)
        entry.updated_at = utcnow()
    elif operation == "delete":
        entry = session.get(Entry, str(mutation["entry_id"]))
        if entry is None:
            raise ValueError(f"delete target not found: {mutation['entry_id']}")
        session.delete(entry)
    else:
        raise ValueError(f"unknown card mutation: {operation}")


def _card_evidence_valid(card: RecentCard, entries: dict[str, Entry]) -> bool:
    if not card.evidence_json:
        return False
    for item in card.evidence_json:
        entry = entries.get(str(item.get("entry_id") or ""))
        quote = _normalize(str(item.get("quote") or ""))
        if entry is None or len(quote) < 6 or quote not in _normalize(entry.content):
            return False
    return True


def _range_contains(card: RecentCard, expected: str | None) -> bool:
    if not expected:
        return True
    try:
        target = date.fromisoformat(expected)
        start = date.fromisoformat(str(card.range_json.get("start"))[:10])
        end = date.fromisoformat(str(card.range_json.get("end"))[:10])
    except (TypeError, ValueError):
        return False
    return start <= target <= end


async def _run_card_case(
    card_case: dict[str, Any],
    entries_data: list[dict[str, Any]],
    mode: str,
    settings: Settings,
    now: datetime,
) -> CardResult:
    split = str(card_case.get("split") or "test")
    scenario = str(card_case.get("scenario") or "")
    base_ids = set(card_case.get("base_entries") or [item["id"] for item in entries_data])
    base = [item for item in entries_data if item["id"] in base_ids]
    temp_dir = Path(tempfile.mkdtemp(prefix="logsight-card-eval-"))
    engine = None
    started = time.perf_counter()
    try:
        engine, session_factory = _create_db(temp_dir / "eval.db")
        session = session_factory()
        try:
            _seed_entries(session, base)
        finally:
            session.close()

        generator = CardGenerator(
            session_factory,
            engine=_card_engine(mode, settings),
            settings=settings,
            now_fn=lambda: now,
        )
        # Edit / backdate / delete / multi-entry scenarios need a previous card
        # so the generator's changed-entry detection is actually exercised.
        if scenario in {"edit", "backdate", "delete", "multi-entry"}:
            session = session_factory()
            try:
                get_or_create_meta(session)
                first_revision = bump_revision(session)
                session.commit()
            finally:
                session.close()
            if await generator.generate(first_revision) is None:
                return CardResult(
                    case_id=str(card_case.get("id")),
                    split=split,
                    scenario=scenario,
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                    error="no_initial_card",
                )

        session = session_factory()
        try:
            for mutation in card_case.get("mutations") or []:
                _apply_mutation(session, mutation)
            session.commit()
            get_or_create_meta(session)
            revision = bump_revision(session)
            session.commit()
        finally:
            session.close()

        target_started = time.perf_counter()
        card = await generator.generate(revision)
        latency_ms = (time.perf_counter() - target_started) * 1000
        if card is None:
            return CardResult(
                case_id=str(card_case.get("id")),
                split=split,
                scenario=scenario,
                diary_revision=revision,
                latency_ms=round(latency_ms, 1),
                error="no_card",
            )

        second = await generator.generate(revision)
        first_current = await generator.ensure_current()
        second_current = await generator.ensure_current()
        session = session_factory()
        try:
            duplicate_count = int(
                session.scalar(
                    select(func.count())
                    .select_from(RecentCard)
                    .where(RecentCard.diary_revision == revision)
                )
                or 0
            )
            entries_now = _entry_map(session)
        finally:
            session.close()
        session = session_factory()
        try:
            bump_revision(session)
            session.commit()
        finally:
            session.close()
        updated = await generator.ensure_current()
        duplicate = duplicate_count > 1 or (second is not None and second.id != card.id)
        sync_ok = bool(
            first_current is not None
            and second_current is not None
            and first_current.id == second_current.id == card.id
            and updated is not None
            and updated.diary_revision == revision + 1
            and updated.id != card.id
        )
        deleted_id = str(card_case.get("expect_deleted_entry") or "")
        cited = {str(item.get("entry_id") or "") for item in (card.evidence_json or [])}
        return CardResult(
            case_id=str(card_case.get("id")),
            split=split,
            scenario=scenario,
            card_id=card.id,
            diary_revision=revision,
            observation=card.observation,
            suggestions=list(card.suggestions_json or []),
            evidence=[dict(item) for item in (card.evidence_json or [])],
            evidence_valid=_card_evidence_valid(card, entries_now),
            duplicate_generated=duplicate,
            sync_ok=sync_ok,
            deleted_entry_cited=bool(deleted_id and deleted_id in cited),
            range_contains_expected=_range_contains(
                card, card_case.get("expect_range_contains")
            ),
            latency_ms=round(latency_ms, 1),
        )
    except Exception as exc:  # noqa: BLE001 - record and continue the card sweep
        return CardResult(
            case_id=str(card_case.get("id")),
            split=split,
            scenario=scenario,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
            error=type(exc).__name__,
        )
    finally:
        if engine is not None:
            engine.dispose()
        shutil.rmtree(temp_dir, ignore_errors=True)


def run_card_cases(
    cards: list[dict[str, Any]],
    fixture: Any = None,
    corpus: Path | str | None = None,
    mode: str = "mock",
    web_mode: str = "mock",
    now: datetime | str | None = None,
) -> list[CardResult]:
    return asyncio.run(_run_card_cases(cards, fixture, corpus, mode, web_mode, now))


async def _run_card_cases(
    cards: list[dict[str, Any]],
    fixture: Any,
    corpus: Path | str | None,
    mode: str,
    web_mode: str,
    now: datetime | str | None,
) -> list[CardResult]:
    entries_data = load_entries(fixture=fixture, corpus=corpus)
    moment = parse_now(now)
    settings = make_settings(mode, web_mode)
    results: list[CardResult] = []
    for card_case in cards:
        results.append(await _run_card_case(card_case, entries_data, mode, settings, moment))
    return results


# ---------------------------------------------------------------------------
# reporting / CLI
# ---------------------------------------------------------------------------


def parse_now(value: datetime | str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    try:
        day = date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"--now must be YYYY-MM-DD: {value}") from exc
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=timezone.utc)


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return path.name


def _card_failures(cards: list[CardResult]) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    for card in cards:
        reasons: list[str] = []
        if card.error:
            reasons.append("error")
        if not card.evidence_valid:
            reasons.append("evidence")
        if card.duplicate_generated:
            reasons.append("duplicate")
        if not card.sync_ok:
            reasons.append("sync")
        if card.deleted_entry_cited:
            reasons.append("deleted_entry")
        if not card.range_contains_expected:
            reasons.append("range")
        if reasons:
            failures.append({"case_id": card.case_id, "reasons": reasons})
    return failures


def _markdown(summary: dict[str, Any], meta: dict[str, Any]) -> str:
    chat = summary["chat"]
    cards = summary.get("cards")
    lines = [
        f"# Logsight chat-recall eval ({meta['mode']})",
        "",
        f"- Date: {meta['generated_at']}",
        f"- Splits: {', '.join(meta['splits'])}",
        f"- Now: {meta['now']}",
        f"- Source: {meta['source']}",
        f"- Mode: {meta['mode']} / web {meta['web']}",
        f"- Cases: {chat['cases']} ({chat['errors']} errors)",
        "",
        "## Deterministic L1 metrics",
        "",
        "| metric | value | target |",
        "|---|---:|---:|",
    ]
    targets = {
        "evidence_valid": 1.0,
        "date_consistent": 1.0 if "test" in meta["splits"] else 0.95,
        "critical_must_cite": 1.0,
        "noncritical_must_cite": 0.90,
        "must_not_claim_violations": 0,
        "refusal_correct": 1.0,
        "range_violations": 0,
        "range_match": 1.0,
        "web_leak_violations": 0,
        "web_source_valid": 1.0,
        "web_required_met": 1.0,
    }
    for key in (
        "evidence_valid",
        "date_consistent",
        "critical_must_cite",
        "noncritical_must_cite",
        "must_not_claim_violations",
        "refusal_correct",
        "range_violations",
        "range_match",
        "web_leak_violations",
        "web_source_valid",
        "web_required_met",
    ):
        lines.append(f"| {key} | {chat[key]} | {targets[key]} |")
    lines.extend(
        [
            "",
            "- Latency p50 / p95 / max: "
            f"{chat['latency_p50_ms']} / {chat['latency_p95_ms']} / {chat['latency_max_ms']} ms",
            f"- Cost median / total: ${chat['cost_median_usd']} / ${chat['cost_total_usd']}",
            f"- Must-cite misses: {len(chat['must_cite_misses'])}",
            f"- Cross-session claim flags: {chat['cross_session_violations']}",
            f"- Unexpected refusals: {chat['unexpected_refusals']}",
        ]
    )
    if cards is not None:
        lines.extend(
            [
                "",
                "## Card checks",
                "",
                "| metric | value | target |",
                "|---|---:|---:|",
                f"| card_evidence_valid | {cards['card_evidence_valid']} | 1.0 |",
                f"| card_duplicates | {cards['card_duplicates']} | 0 |",
                f"| card_sync | {cards['card_sync']} | 1.0 |",
                f"| card_deleted_entry_citations | {cards['card_deleted_entry_citations']} | 0 |",
                "",
                f"- Cards: {cards['cards']} ({cards['errors']} errors); "
                f"scenarios: {', '.join(cards['card_scenarios']) or 'none'}",
            ]
        )
    failures = meta.get("failures") or {}
    lines.extend(["", "## Failure categories (ids only)", ""])
    if failures:
        for case_id, reasons in failures.items():
            lines.append(f"- `{case_id}`: {', '.join(reasons)}")
    else:
        lines.append("- none")
    if cards is not None:
        card_failures = meta.get("card_failures") or []
        lines.extend(["", "## Card failure categories (ids only)", ""])
        if card_failures:
            for item in card_failures:
                lines.append(f"- `{item['case_id']}`: {', '.join(item['reasons'])}")
        else:
            lines.append("- none")
    lines.extend(
        [
            "",
            "## Caveats",
            "",
            "- Mock runs are a harness smoke test, not a quality pass. Live Test + author review are the gate.",
            "- Test is frozen: run it once, do not tune prompts on it. "
            "Report sample sizes, not per-category precision.",
            "- Results contain aggregate metrics and failure ids only; no diary text, questions, or answers.",
        ]
    )
    return "\n".join(lines) + "\n"


def _default_output(splits: list[str], moment: datetime) -> Path:
    label = "-".join(splits)
    return EVAL_DIR / "results" / f"{moment.date().isoformat()}-chat-{label}.md"


def _write_outputs(
    results: list[CaseResult],
    cards: list[CardResult] | None,
    meta: dict[str, Any],
    summary: dict[str, Any],
    out_path: Path,
    json_path: Path,
) -> None:
    failures = failure_reasons(results)
    card_failures = _card_failures(cards or [])
    meta["failures"] = failures
    meta["card_failures"] = card_failures
    payload = {
        "meta": meta,
        "summary": summary,
        "failures": failures,
        "card_failures": card_failures,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_markdown(summary, meta), encoding="utf-8")
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _write_judge_input(path: Path, results: list[CaseResult]) -> None:
    items = [
        {
            "case_id": result.case_id,
            "question": result.question,
            "answer": result.answer,
            "evidence": [
                {
                    "entry_id": item.get("entry_id"),
                    "entry_date": item.get("entry_date"),
                    "quote": item.get("quote"),
                    "note": item.get("note"),
                }
                for item in result.evidence
            ],
            "used_ranges": result.used_ranges,
            "web_sources": result.web_sources,
            "search_queries": result.search_queries,
            "web_searches": result.web_searches,
        }
        for result in results
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


async def _main(args: argparse.Namespace) -> int:
    splits = parse_splits(args.split)
    cases = select_cases(args.split, args.cases)
    if not cases:
        print("no cases selected", file=sys.stderr)
        return 2
    cards = select_cards(args.cards, args.split) if args.cards else []
    if args.cards and not cards:
        print("no cards selected", file=sys.stderr)
        return 2
    entries = load_entries(fixture=args.fixture, corpus=args.corpus)
    if args.dump_ids:
        print(
            json.dumps(
                {
                    "entries": [
                        {"id": item["id"], "date": item["date"], "family": item.get("family")}
                        for item in sorted(entries, key=lambda value: value["date"])
                    ]
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    moment = parse_now(args.now)
    chat_results = await _run_cases(cases, entries, None, args.mode, args.web, args.now)
    card_results = None
    if cards:
        card_results = await _run_card_cases(
            cards, entries, None, args.mode, args.web, args.now
        )
    summary = score_all(chat_results, card_results, None)
    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "web": args.web,
        "splits": splits,
        "now": moment.isoformat(),
        "source": (
            f"fixture:{_display_path(Path(args.fixture))}"
            if args.fixture
            else f"corpus:{_display_path(Path(args.corpus))}"
        ),
        "cases": len(chat_results),
        "cards": len(card_results or []),
        "adversarial_cases": sum(1 for case in cases if case.get("adversarial")),
    }
    out_path = Path(args.out) if args.out else _default_output(splits, moment)
    json_path = Path(args.json_out) if args.json_out else out_path.with_suffix(".json")
    _write_outputs(chat_results, card_results, meta, summary, out_path, json_path)
    if args.judge_input:
        _write_judge_input(Path(args.judge_input), chat_results)
    print(f"wrote {out_path} and {json_path}")
    print(
        f"cases={summary['chat']['cases']} errors={summary['chat']['errors']} "
        f"cards={summary['cards']['cards'] if summary['cards'] else 0}"
    )
    if summary["chat"]["errors"] or (summary["cards"] and summary["cards"]["errors"]):
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline chat-recall eval harness")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", help="synthetic fixture JSON (CI)")
    source.add_argument("--corpus", help="author-local diary markdown directory")
    parser.add_argument(
        "--split",
        default="all",
        help="dev,validation | test | all (default: all)",
    )
    parser.add_argument(
        "--cases",
        action="append",
        default=None,
        help="override case file(s); default eval/chat_cases/<split>.json",
    )
    parser.add_argument("--cards", default=None, help="card case JSON")
    parser.add_argument("--mode", choices=("mock", "deepseek"), default="mock")
    parser.add_argument("--web", choices=("mock", "zhipu"), default="mock")
    parser.add_argument("--now", default=DEFAULT_NOW, help="fixed server time (YYYY-MM-DD)")
    parser.add_argument("--out", default=None, help="Markdown output path")
    parser.add_argument("--json-out", default=None, help="JSON output path")
    parser.add_argument(
        "--judge-input",
        default=None,
        help="write local-only judge input (contains answers; never commit it)",
    )
    parser.add_argument(
        "--dump-ids",
        action="store_true",
        help="print seeded entry ids (useful for --corpus local labels)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_main(args))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
