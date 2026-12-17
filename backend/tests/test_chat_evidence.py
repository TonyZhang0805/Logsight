from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.chat.evidence import EvidenceError, fallback_answer, repair_message, validate_answer
from app.chat.schemas import ChatAnswerDraft, TimeRange
from app.core.hash import hash_content
from app.models import Entry

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
JUNE = TimeRange(date(2026, 6, 1), date(2026, 6, 30), "六月")
SEPTEMBER = TimeRange(date(2026, 9, 1), date(2026, 9, 30), "九月")
JUNE_QUOTE = "六月的雨下个不停"
SEPTEMBER_QUOTE = "九月我开始投简历"


def make_entries(db) -> dict[str, Entry]:
    entries = [
        Entry(
            entry_date=date(2026, 6, 12),
            content="六月的雨下个不停，我在窗边坐了很久。",
            content_hash=hash_content("六月的雨下个不停，我在窗边坐了很久。"),
        ),
        Entry(
            entry_date=date(2026, 9, 20),
            content="九月我开始投简历，心里没底，但还是投了。",
            content_hash=hash_content("九月我开始投简历，心里没底，但还是投了。"),
        ),
    ]
    db.add_all(entries)
    db.commit()
    for entry in entries:
        db.refresh(entry)
    return {entry.id: entry for entry in entries}


def entries_for(mapping: dict[str, Entry], by_date: str) -> Entry:
    wanted = date.fromisoformat(by_date)
    return next(entry for entry in mapping.values() if entry.entry_date == wanted)


def recall_draft(entry_id: str, quote: str, **overrides) -> ChatAnswerDraft:
    payload = {
        "answer_type": "recall",
        "answer": "你那天在窗边坐了很久。",
        "evidence": [{"entry_id": entry_id, "quote": quote, "note": "窗边"}],
    }
    payload.update(overrides)
    return ChatAnswerDraft.model_validate(payload)


def test_recall_without_evidence_is_rejected(db):
    mapping = make_entries(db)

    with pytest.raises(EvidenceError) as exc:
        validate_answer(
            ChatAnswerDraft(answer_type="recall", answer="你最近很好", evidence=[]),
            mapping,
            set(mapping),
            [JUNE],
            NOW,
        )

    assert exc.value.reason == "no_evidence"


@pytest.mark.parametrize("answer_type", ["clarify", "refusal", "support"])
def test_non_recall_answers_allow_zero_evidence(db, answer_type):
    mapping = make_entries(db)

    answer = validate_answer(
        ChatAnswerDraft(answer_type=answer_type, answer="我在这儿。"),
        mapping,
        set(mapping),
        [JUNE],
        NOW,
    )

    assert answer.answer_type == answer_type
    assert answer.evidence == []


def test_quote_must_be_exact_and_at_least_six_chars(db):
    mapping = make_entries(db)
    june = entries_for(mapping, "2026-06-12")
    seen = set(mapping)

    with pytest.raises(EvidenceError) as short:
        validate_answer(recall_draft(june.id, "雨下"), mapping, seen, [JUNE], NOW)
    assert short.value.reason == "quote_too_short"

    with pytest.raises(EvidenceError) as fabricated:
        validate_answer(recall_draft(june.id, "编造的一句话"), mapping, seen, [JUNE], NOW)
    assert fabricated.value.reason == "quote_not_found"

    # A near miss (one word changed) is not repaired.
    with pytest.raises(EvidenceError) as changed:
        validate_answer(recall_draft(june.id, "六月的雨下个没完"), mapping, seen, [JUNE], NOW)
    assert changed.value.reason == "quote_not_found"


def test_valid_recall_fills_entry_snapshot(db):
    mapping = make_entries(db)
    june = entries_for(mapping, "2026-06-12")

    answer = validate_answer(recall_draft(june.id, JUNE_QUOTE), mapping, set(mapping), [JUNE], NOW)

    assert answer.answer_type == "recall"
    assert answer.answer == "你那天在窗边坐了很久。"
    assert len(answer.evidence) == 1
    evidence = answer.evidence[0]
    assert evidence.entry_id == june.id
    assert evidence.quote == JUNE_QUOTE
    assert evidence.note == "窗边"
    assert evidence.entry_date == date(2026, 6, 12)
    assert evidence.entry_updated_at is not None
    assert evidence.entry_updated_at == june.updated_at
    assert evidence.content_hash == june.content_hash
    assert evidence.entry_exists is True
    assert evidence.entry_changed is False


def test_entry_must_be_in_seen_ids(db):
    mapping = make_entries(db)
    june = entries_for(mapping, "2026-06-12")
    seen = {entry.id for entry in mapping.values() if entry.id != june.id}

    with pytest.raises(EvidenceError) as exc:
        validate_answer(recall_draft(june.id, JUNE_QUOTE), mapping, seen, [JUNE], NOW)

    assert exc.value.reason == "entry_not_seen"
    assert exc.value.detail == june.id


def test_entry_must_exist_in_database(db):
    mapping = make_entries(db)

    with pytest.raises(EvidenceError) as exc:
        validate_answer(recall_draft("ghost-id", JUNE_QUOTE), mapping, {"ghost-id"}, [JUNE], NOW)

    assert exc.value.reason == "entry_not_found"
    assert exc.value.detail == "ghost-id"


def test_entry_must_be_in_range_union(db):
    mapping = make_entries(db)
    september = entries_for(mapping, "2026-09-20")
    seen = set(mapping)

    with pytest.raises(EvidenceError) as exc:
        validate_answer(recall_draft(september.id, SEPTEMBER_QUOTE), mapping, seen, [JUNE], NOW)
    assert exc.value.reason == "entry_out_of_range"

    answer = validate_answer(
        recall_draft(september.id, SEPTEMBER_QUOTE), mapping, seen, [JUNE, SEPTEMBER], NOW
    )
    assert answer.evidence[0].entry_date == date(2026, 9, 20)


def test_answer_allows_at_most_six_evidence(db):
    mapping = make_entries(db)
    june = entries_for(mapping, "2026-06-12")
    evidence = [{"entry_id": june.id, "quote": JUNE_QUOTE} for _ in range(7)]

    with pytest.raises(EvidenceError) as exc:
        validate_answer(
            ChatAnswerDraft.model_validate(
                {"answer_type": "recall", "answer": "很多证据", "evidence": evidence}
            ),
            mapping,
            set(mapping),
            [JUNE],
            NOW,
        )

    assert exc.value.reason == "too_many_evidence"


def test_quote_whitespace_is_normalized_but_not_reworded(db):
    content = "那天我\n\n 坐  在窗边，听雨。"
    entry = Entry(entry_date=date(2026, 6, 20), content=content, content_hash=hash_content(content))
    db.add(entry)
    db.commit()
    db.refresh(entry)
    mapping = {entry.id: entry}

    answer = validate_answer(
        recall_draft(entry.id, "那天我 坐 在窗边"), mapping, set(mapping), [JUNE], NOW
    )
    assert answer.evidence[0].entry_id == entry.id


def test_pure_punctuation_quote_is_rejected(db):
    content = "结束了。。。。。。然后我回家了。"
    entry = Entry(entry_date=date(2026, 6, 20), content=content, content_hash=hash_content(content))
    db.add(entry)
    db.commit()
    db.refresh(entry)
    mapping = {entry.id: entry}

    with pytest.raises(EvidenceError) as exc:
        validate_answer(recall_draft(entry.id, "。。。。。。"), mapping, set(mapping), [JUNE], NOW)

    assert exc.value.reason == "quote_not_meaningful"


def test_used_ranges_default_to_current_ranges_and_limitations_keep(db):
    mapping = make_entries(db)
    june = entries_for(mapping, "2026-06-12")

    answer = validate_answer(
        recall_draft(june.id, JUNE_QUOTE, limitations="六月只有几篇日记。"),
        mapping,
        set(mapping),
        [JUNE],
        NOW,
    )

    assert [item.model_dump() for item in answer.used_ranges] == [JUNE.model_dump()]
    assert answer.limitations == "六月只有几篇日记。"


def test_answer_date_must_be_backed_by_evidence_or_question(db):
    mapping = make_entries(db)
    june = entries_for(mapping, "2026-06-12")
    wrong = recall_draft(june.id, JUNE_QUOTE, answer="七月三日那天你坐在窗边。")
    with pytest.raises(EvidenceError) as exc:
        validate_answer(wrong, mapping, set(mapping), [JUNE], NOW)
    assert exc.value.reason == "unsupported_date"
    assert exc.value.detail == "7月3日"

    allowed = recall_draft(june.id, JUNE_QUOTE, answer="六月十二日那天你坐在窗边。")
    answer = validate_answer(
        allowed, mapping, set(mapping), [JUNE], NOW, question="六月十二日你在干嘛？"
    )
    assert answer.answer.startswith("六月十二日")


def test_answer_may_add_the_year_to_a_yearless_question_date(db):
    mapping = make_entries(db)
    answer = validate_answer(
        ChatAnswerDraft(
            answer_type="refusal",
            answer="我没有找到2026年12月5日的日记。",
        ),
        mapping,
        set(mapping),
        [JUNE],
        NOW,
        question="12月5日有日记吗？",
    )
    assert answer.answer_type == "refusal"

    with pytest.raises(EvidenceError) as exc:
        validate_answer(
            ChatAnswerDraft(
                answer_type="refusal",
                answer="我没有找到2026年12月5日的日记。",
            ),
            mapping,
            set(mapping),
            [JUNE],
            NOW,
            question="2025年12月5日有日记吗？",
        )
    assert exc.value.reason == "unsupported_date"


def test_yearless_question_date_only_accepts_a_backed_year(db):
    mapping = make_entries(db)
    content = "十二月五日那天，我在窗边坐了很久很久。"
    entry = Entry(entry_date=date(2026, 12, 5), content=content, content_hash=hash_content(content))
    db.add(entry)
    db.commit()
    db.refresh(entry)
    mapping[entry.id] = entry
    december = TimeRange(date(2026, 12, 1), date(2026, 12, 31), "十二月")

    allowed = recall_draft(
        entry.id,
        "我在窗边坐了很久很久",
        answer="2026年12月5日你在窗边坐了很久。",
    )
    validate_answer(
        allowed, mapping, set(mapping), [december], NOW, question="12月5日有日记吗？"
    )

    for wrong_year in ("2025", "1999"):
        wrong = recall_draft(
            entry.id,
            "我在窗边坐了很久很久",
            answer=f"{wrong_year}年12月5日你在窗边坐了很久。",
        )
        with pytest.raises(EvidenceError) as exc:
            validate_answer(
                wrong, mapping, set(mapping), [december], NOW, question="12月5日有日记吗？"
            )
        assert exc.value.reason == "unsupported_date"
        assert exc.value.detail == f"{wrong_year}年12月5日"


def test_used_ranges_cannot_widen_beyond_context(db):
    mapping = make_entries(db)
    june = entries_for(mapping, "2026-06-12")
    draft = recall_draft(
        june.id,
        JUNE_QUOTE,
        used_ranges=[{"start": "2026-06-01", "end": "2026-07-31", "role": "primary"}],
    )

    with pytest.raises(EvidenceError) as exc:
        validate_answer(draft, mapping, set(mapping), [JUNE], NOW)

    assert exc.value.reason == "range_outside_context"


def test_fallback_answer_is_a_warm_refusal_with_ranges():
    answer = fallback_answer([JUNE])

    assert answer.answer_type == "refusal"
    assert answer.evidence == []
    assert "没有找到足够的细节，不想替你编" in answer.answer
    assert "六月" in answer.answer
    assert [item.label for item in answer.used_ranges] == ["六月"]


def test_fallback_answer_does_not_repeat_diary_in_full_scope():
    answer = fallback_answer([TimeRange(date(2026, 6, 1), date(2026, 12, 12), "全部日记")])

    assert "全部日记的日记" not in answer.answer
    assert "全部的日记" in answer.answer


def test_repair_message_can_name_specific_repair_targets():
    unsupported = repair_message("unsupported_date", "7月3日")
    assert "7月3日" in unsupported
    assert "补上" in unsupported

    missing = repair_message("entry_not_found", "ghost-id")
    assert "ghost-id" in missing


def test_repair_message_names_the_failure():
    reasons = [
        "no_evidence",
        "too_many_evidence",
        "missing_entry_id",
        "entry_not_found",
        "entry_not_seen",
        "entry_out_of_range",
        "quote_too_short",
        "quote_not_meaningful",
        "quote_not_found",
        "range_outside_context",
        "unsupported_date",
    ]
    messages = {reason: repair_message(reason) for reason in reasons}

    assert len(set(messages.values())) == len(reasons)
    assert "JSON" in messages["no_evidence"]
    assert "6" in messages["too_many_evidence"]
    assert "范围" in messages["entry_out_of_range"]
    assert "逐字" in messages["quote_not_found"]
    assert "上下文" in messages["entry_not_seen"]
