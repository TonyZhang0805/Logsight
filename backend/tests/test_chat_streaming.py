from __future__ import annotations

from app.chat.streaming import AnswerStreamExtractor


def feed_all(extractor: AnswerStreamExtractor, chunks: list[str]) -> str:
    return "".join(extractor.feed(chunk) for chunk in chunks)


def test_extracts_answer_across_arbitrary_fragments():
    extractor = AnswerStreamExtractor()
    chunks = [
        '{"action":"answer","answer_type":"recall","answer":"你',
        "那天坐在窗边，",
        "雨下个不停。",
        '","evidence":[]}',
    ]
    text = feed_all(extractor, chunks)
    assert text == "你那天坐在窗边，雨下个不停。"


def test_does_not_leak_tool_action_text():
    extractor = AnswerStreamExtractor()
    chunks = [
        '{"action":"tool","tool":"search_entries","arguments":{"query":"下雨"},',
        '"answer":"不应该出现"}',
    ]
    assert feed_all(extractor, chunks) == ""


def test_handles_escaped_quotes_and_unicode_escape():
    extractor = AnswerStreamExtractor()
    chunks = [
        '{"action":"answer","answer":"他说\\"',
        '走吧\\"，然后\\u4e0b',
        '雨了"}',
    ]
    assert feed_all(extractor, chunks) == '他说"走吧"，然后下雨了'


def test_omitted_action_defaults_to_answer_and_streams():
    extractor = AnswerStreamExtractor()
    assert extractor.feed('{"answer":"先到') == "先到"
    assert extractor.feed('","answer_type":"recall"}') == ""
