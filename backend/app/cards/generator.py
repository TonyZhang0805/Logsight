from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.cards.prompts import build_card_prompt
from app.chat.schemas import CardDraft, ChatEvidence, RecentCardRead, TimeRange
from app.core.config import Settings
from app.engine import get_engine
from app.models import DiaryMeta, Entry, RecentCard
from app.services.diary import get_or_create_meta, get_revision, recent_entries

logger = logging.getLogger(__name__)


def has_entries(db: Session) -> bool:
    return bool(db.scalar(select(func.count()).select_from(Entry)) or 0)


def current_card(db: Session) -> RecentCard | None:
    """The visible card is empty when there is no diary to be about."""
    if not has_entries(db):
        return None
    return db.scalar(select(RecentCard).order_by(RecentCard.diary_revision.desc()).limit(1))


def reset_generating_revision(db: Session) -> None:
    """Drop a lock left by a process that died mid-generation.

    The in-flight work is process-local; a later start must be allowed to
    regenerate the current revision instead of waiting forever.
    """
    meta = db.get(DiaryMeta, 1)
    if meta is not None and meta.generating_revision is not None:
        meta.generating_revision = None
        db.commit()


_SENTENCE = re.compile(r"(?<=[。！？!?])|\n")
_DIAGNOSIS = ("抑郁", "焦虑症", "创伤后", "双相", "精神分裂", "心理疾病", "诊断")


def _sentence(text: str) -> str:
    for item in _SENTENCE.split(text):
        if item and item.strip():
            return item.strip()
    return text[:80]


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _validate_draft(
    draft: CardDraft,
    entries: dict[str, Entry],
) -> tuple[str, list[str], list[ChatEvidence]] | None:
    observation = draft.observation.strip()
    suggestions = [item.strip() for item in draft.suggestions if item.strip()][:3]
    if not observation or len(suggestions) < 2 or any(word in observation for word in _DIAGNOSIS):
        return None
    evidence: list[ChatEvidence] = []
    for item in draft.evidence[:3]:
        entry = entries.get(item.entry_id)
        quote = item.quote.strip()
        if entry is None or len(_normalize(quote)) < 6:
            continue
        if _normalize(quote) not in _normalize(entry.content):
            continue
        evidence.append(
            ChatEvidence(
                entry_id=entry.id,
                entry_date=entry.entry_date,
                quote=quote,
                note=item.note,
                entry_updated_at=entry.updated_at,
                content_hash=entry.content_hash,
            )
        )
    if not evidence:
        return None
    return observation, suggestions, evidence


def _fallback(entry: Entry) -> tuple[str, list[str], list[ChatEvidence]]:
    quote = _sentence(entry.content)
    observation = f"你刚写了 {entry.entry_date.month} 月 {entry.entry_date.day} 日这篇。要不要从这天聊起？"
    suggestions = [
        "这篇里，你最想多说的部分是什么？",
        "要不要把这几天的日记连起来看看？",
    ]
    evidence = [
        ChatEvidence(
            entry_id=entry.id,
            entry_date=entry.entry_date,
            quote=quote,
            note="最新一篇",
            entry_updated_at=entry.updated_at,
            content_hash=entry.content_hash,
        )
    ]
    return observation, suggestions, evidence


def serialize_card(db: Session, card: RecentCard) -> RecentCardRead:
    evidence: list[ChatEvidence] = []
    for item in card.evidence_json or []:
        try:
            parsed = ChatEvidence.model_validate(item)
        except Exception:
            continue
        current = db.get(Entry, parsed.entry_id)
        parsed.entry_exists = current is not None
        parsed.entry_changed = bool(
            current is not None and current.content_hash != parsed.content_hash
        )
        evidence.append(parsed)
    try:
        range_value = TimeRange.model_validate(card.range_json)
    except Exception:
        range_value = None
    return RecentCardRead(
        id=card.id,
        diary_revision=card.diary_revision,
        observation=card.observation,
        suggestions=list(card.suggestions_json or []),
        evidence=evidence,
        range=range_value,
        status=card.status,
        created_at=card.created_at,
    )


class CardGenerator:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        engine=None,
        settings: Settings | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings or Settings()
        self.engine = engine or get_engine(self.settings)
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def _latest(self, db: Session) -> RecentCard | None:
        return db.scalar(select(RecentCard).order_by(RecentCard.diary_revision.desc()).limit(1))

    async def ensure_current(self) -> RecentCard | None:
        db = self.session_factory()
        try:
            revision = get_revision(db)
            latest = self._latest(db)
            if latest is not None and latest.diary_revision >= revision:
                return latest
            return await self.generate(revision)
        finally:
            db.close()

    @staticmethod
    def _release_lock(db: Session, target: int) -> None:
        db.execute(
            update(DiaryMeta)
            .where(DiaryMeta.id == 1, DiaryMeta.generating_revision == target)
            .values(generating_revision=None)
        )

    async def generate(self, revision: int | None = None) -> RecentCard | None:
        db = self.session_factory()
        latest: RecentCard | None = None
        target: int | None = None
        try:
            current = get_revision(db)
            target = current if revision is None else revision
            latest = self._latest(db)
            if latest is not None and latest.diary_revision >= target:
                return latest
            if target != current:
                # A queued background task can carry an old revision. Let the
                # current revision generate its own card; a stale target must
                # not steal the current generation's lock.
                return latest
            get_or_create_meta(db)
            acquired = db.execute(
                update(DiaryMeta)
                .where(
                    DiaryMeta.id == 1,
                    DiaryMeta.revision == target,
                    or_(
                        DiaryMeta.generating_revision.is_(None),
                        DiaryMeta.generating_revision != target,
                    ),
                )
                .values(generating_revision=target)
            )
            db.commit()
            if acquired.rowcount == 0:
                return latest

            entries = list(
                db.scalars(select(Entry).order_by(Entry.entry_date.desc()).limit(40)).all()
            )
            if not entries:
                db.execute(delete(RecentCard))
                self._release_lock(db, target)
                db.commit()
                return None
            entries_asc = list(reversed(entries))
            previous = latest
            if previous is None:
                changed = entries_asc[-5:]
            else:
                # The latest-40 window is prompt context, not the change set.
                # An old-date entry may be edited after that window fills up.
                all_entries = list(db.scalars(select(Entry).order_by(Entry.entry_date)).all())
                changed = [
                    entry for entry in all_entries if entry.updated_at > previous.created_at
                ]
            if not changed:
                changed = entries_asc[-3:]
            recent = recent_entries(db, days=30, now=self.now_fn())
            if not recent:
                recent = entries_asc[-10:]
            prompt = build_card_prompt(changed, recent, previous)
            draft = await self.engine.card(prompt)

            # The model call is the long await. Do not write a card for a diary
            # that changed (or was wiped) in the meantime. Reasserting the lock
            # is an UPDATE, so this check and the insert share one write
            # transaction with concurrent revision bumps.
            reacquired = db.execute(
                update(DiaryMeta)
                .where(
                    DiaryMeta.id == 1,
                    DiaryMeta.revision == target,
                    DiaryMeta.generating_revision == target,
                )
                .values(generating_revision=target)
            )
            if reacquired.rowcount == 0:
                self._release_lock(db, target)
                db.commit()
                return self._latest(db)

            latest = self._latest(db)
            if latest is not None and latest.diary_revision >= target:
                self._release_lock(db, target)
                db.commit()
                return latest

            range_start = changed[0].entry_date
            range_end = changed[-1].entry_date
            # A card's evidence must be answerable inside the range it exposes
            # as its time anchor. The prompt still includes recent context
            # outside that range, so reject citations from outside it.
            cited_entries = {
                entry.id: entry
                for entry in entries_asc
                if range_start <= entry.entry_date <= range_end
            }
            cited_entries.update(
                {
                    entry.id: entry
                    for entry in changed
                    if range_start <= entry.entry_date <= range_end
                }
            )
            validated = _validate_draft(draft, cited_entries)
            if validated is None:
                # Keep the fallback evidence inside the range derived from
                # `changed`; the latest diary entry may be a different day.
                observation, suggestions, evidence = _fallback(changed[-1])
            else:
                observation, suggestions, evidence = validated
            card = RecentCard(
                diary_revision=target,
                observation=observation,
                suggestions_json=suggestions,
                evidence_json=[item.model_dump(mode="json") for item in evidence],
                range_json=TimeRange(range_start, range_end, "最近更新").model_dump(mode="json"),
                status="ready",
                model=getattr(self.engine, "engine_mode", "mock"),
                prompt_version="v4-card",
            )
            db.add(card)
            self._release_lock(db, target)
            db.commit()
            db.refresh(card)
            return card
        except Exception:
            db.rollback()
            logger.exception("recent card generation failed")
            if target is not None:
                try:
                    self._release_lock(db, target)
                    db.commit()
                except Exception:
                    db.rollback()
                    logger.exception("failed to release recent card generation lock")
            return latest
        finally:
            db.close()


def refresh_recent_card(revision: int | None = None) -> None:
    import asyncio

    from app.core.db import SessionLocal

    try:
        asyncio.run(CardGenerator(SessionLocal).generate(revision))
    except Exception:
        logger.exception("background recent card refresh failed")
