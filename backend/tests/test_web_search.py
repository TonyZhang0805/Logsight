from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from datetime import date

import httpx
import pytest

from app.core.config import Settings
from app.models import Entry
from app.services.web_search import (
    MAX_QUERY_CHARS,
    SNIPPET_MAX_CHARS,
    NullProvider,
    WebResult,
    WebSearchError,
    ZhipuProvider,
    get_web_search_provider,
    query_leaks_diary,
)

ENDPOINT = "https://open.bigmodel.cn/api/paas/v4/web_search"
DEFAULT_REQUEST_ID = "logsight-web-search"


def _settings(**overrides) -> Settings:
    values = {"_env_file": None, "zhipu_api_key": "fake.key"}
    values.update(overrides)
    return Settings(**values)


def _entry(content: str) -> Entry:
    return Entry(entry_date=date(2026, 6, 1), content=content, content_hash="hash")


def _mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_zhipu_request_body_and_headers():
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"search_result": []})

    async with _mock_client(handler) as client:
        provider = ZhipuProvider("fake.key", client=client)
        results = await provider.search("示例城市 天气", 3)

    assert results == []
    request = captured["request"]
    assert isinstance(request, httpx.Request)
    assert request.method == "POST"
    assert str(request.url) == ENDPOINT
    assert request.headers["Authorization"] == "Bearer fake.key"
    assert request.headers["Content-Type"] == "application/json"
    body = json.loads(request.content)
    assert body == {
        "search_query": "示例城市 天气",
        "search_engine": "search_std",
        "search_intent": False,
        "count": 3,
        "content_size": "medium",
        "search_recency_filter": "noLimit",
        "request_id": DEFAULT_REQUEST_ID,
    }


@pytest.mark.asyncio
async def test_zhipu_maps_result_fields_and_truncates_snippet():
    long_content = "港" * 400

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "search_result": [
                    {
                        "title": "示例城市天气",
                        "link": "https://example.com/weather",
                        "content": long_content,
                        "media": "example.com",
                        "publish_date": "2026-12-06",
                    },
                    {
                        "title": "没有日期的结果",
                        "link": "https://example.com/no-date",
                        "content": "短摘要。",
                        "media": "example.com",
                    },
                    {
                        "title": "没有 media 的结果",
                        "link": "https://sub.example.org/no-media",
                        "content": "摘要。",
                    },
                    {"title": "没有链接的结果", "content": "不应出现。"},
                ]
            },
        )

    async with _mock_client(handler) as client:
        results = await ZhipuProvider("fake.key", client=client).search("示例城市 天气", 3)

    assert len(results) == 3
    first, second, third = results
    assert isinstance(first, WebResult)
    assert first.title == "示例城市天气"
    assert first.url == "https://example.com/weather"
    assert first.domain == "example.com"
    assert first.published_date == "2026-12-06"
    assert len(first.snippet) == SNIPPET_MAX_CHARS
    assert second.published_date is None
    assert second.snippet == "短摘要。"
    assert third.domain == "sub.example.org"


@pytest.mark.asyncio
async def test_zhipu_uses_engine_recency_and_clamps_count():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"search_result": []})

    async with _mock_client(handler) as client:
        provider = ZhipuProvider("fake.key", engine="search_pro", client=client)
        await provider.search(" 示例城市 天气 ", 9, recency="oneWeek")
        await provider.search("示例城市 天气", 0)

    assert bodies[0]["search_query"] == "示例城市 天气"
    assert bodies[0]["search_engine"] == "search_pro"
    assert bodies[0]["search_recency_filter"] == "oneWeek"
    assert bodies[0]["count"] == 5
    assert bodies[1]["count"] == 1


@pytest.mark.asyncio
async def test_zhipu_accepts_query_at_limit():
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"search_result": []})

    query = "香" * MAX_QUERY_CHARS
    async with _mock_client(handler) as client:
        await ZhipuProvider("fake.key", client=client).search(query, 1)

    assert captured["body"]["search_query"] == query
    assert len(captured["body"]["search_query"]) == MAX_QUERY_CHARS


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["香" * (MAX_QUERY_CHARS + 1), "   "])
async def test_zhipu_rejects_bad_query_without_request(query: str):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"search_result": []})

    async with _mock_client(handler) as client:
        with pytest.raises(WebSearchError):
            await ZhipuProvider("fake.key", client=client).search(query, 3)

    assert calls == []


@pytest.mark.asyncio
async def test_zhipu_http_error_raises_web_search_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"error": {"code": "1000", "message": "invalid api key"}},
        )

    async with _mock_client(handler) as client:
        with pytest.raises(WebSearchError) as excinfo:
            await ZhipuProvider("fake.key", client=client).search("示例城市 天气", 3)

    message = str(excinfo.value)
    assert "401" in message
    assert "fake.key" not in message


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [1701, 1702, 1703, "1702"])
async def test_zhipu_api_error_codes_raise_web_search_error(code):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"code": code, "message": "联网失败"}})

    async with _mock_client(handler) as client:
        with pytest.raises(WebSearchError) as excinfo:
            await ZhipuProvider("fake.key", client=client).search("示例城市 天气", 3)

    assert str(code) in str(excinfo.value)


@pytest.mark.asyncio
async def test_zhipu_network_error_raises_web_search_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    async with _mock_client(handler) as client:
        with pytest.raises(WebSearchError):
            await ZhipuProvider("fake.key", client=client).search("示例城市 天气", 3)


@pytest.mark.asyncio
async def test_zhipu_invalid_json_raises_web_search_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    async with _mock_client(handler) as client:
        with pytest.raises(WebSearchError):
            await ZhipuProvider("fake.key", client=client).search("示例城市 天气", 3)


@pytest.mark.asyncio
async def test_zhipu_request_id_override_and_fallback():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"search_result": []})

    async with _mock_client(handler) as client:
        provider = ZhipuProvider("fake.key", client=client)
        await provider.search("示例城市 天气", 3, request_id="msg-123456")
        await provider.search("示例城市 天气", 3, request_id="short")

    assert bodies[0]["request_id"] == "msg-123456"
    assert bodies[1]["request_id"] == DEFAULT_REQUEST_ID


@pytest.mark.asyncio
async def test_null_provider_returns_no_results():
    provider = NullProvider()
    assert await provider.search("示例城市 天气") == []
    assert await provider.search("示例城市 天气", 5, recency="oneDay") == []


def test_web_result_is_frozen():
    result = WebResult(
        title="示例城市天气",
        url="https://example.com/weather",
        snippet="多云。",
        domain="example.com",
    )
    with pytest.raises(FrozenInstanceError):
        result.title = "changed"


def test_get_web_search_provider_falls_back_to_null():
    assert isinstance(get_web_search_provider(_settings(zhipu_api_key=None)), NullProvider)
    assert isinstance(get_web_search_provider(_settings(zhipu_api_key="   ")), NullProvider)
    assert isinstance(
        get_web_search_provider(_settings(web_search_provider="none")), NullProvider
    )


def test_get_web_search_provider_builds_zhipu_from_settings():
    provider = get_web_search_provider(_settings(zhipu_search_engine="search_pro"))
    assert isinstance(provider, ZhipuProvider)
    assert provider.engine == "search_pro"

    fallback = get_web_search_provider(_settings(zhipu_search_engine=""))
    assert isinstance(fallback, ZhipuProvider)
    assert fallback.engine == "search_std"


def test_query_leaks_diary_detects_eight_char_overlap():
    entry = _entry("今天在示例大学附近找房子，走了很久。")
    assert query_leaks_diary("示例大学附近找房子", [entry]) is True
    assert query_leaks_diary("示例城市 天气", [entry]) is False


def test_query_leaks_diary_short_query_is_allowed():
    entry = _entry("今天在示例大学附近找房子，走了很久。")
    assert query_leaks_diary("", [entry]) is False
    assert query_leaks_diary("示例城市天气", [entry]) is False
    assert query_leaks_diary("今天在示例大学", [entry]) is False


def test_query_leaks_diary_requires_eight_char_window():
    entry = _entry("今天在示例大学附近找房子，走了很久。")
    assert query_leaks_diary("今天在示例大学附", [entry]) is True


def test_query_leaks_diary_ignores_whitespace_and_width():
    entry = _entry("今天在示例大学 附近找房子，还 ｎｏｔｅｂｏｏｋ。")
    assert query_leaks_diary("示例大学附近 找房子", [entry]) is True
    assert query_leaks_diary("NOTEBOOK 是什么", [entry]) is True


def test_query_leaks_diary_checks_every_entry():
    entries = [
        _entry("今天天气很好，出门走了走。"),
        _entry("社区旧书交换会开张了。我抱去一箱旧杂志，换回一本植物图鉴。"),
    ]
    assert query_leaks_diary("社区旧书交换会开张了", entries) is True
    assert query_leaks_diary("示例城市 天气 怎么样", entries) is False
