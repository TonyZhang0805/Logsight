"""Zhipu Web Search provider, null fallback, and diary leak guard.

The provider is only used server-side; the API key never leaves the process.
Search results are untrusted data: callers must treat snippets as context, not
as diary evidence.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from urllib.parse import urlparse

import httpx

from app.core.config import Settings
from app.models import Entry

ZHIPU_WEB_SEARCH_URL = "https://open.bigmodel.cn/api/paas/v4/web_search"
MAX_QUERY_CHARS = 70
MAX_RESULTS = 5
SNIPPET_MAX_CHARS = 300
DEFAULT_REQUEST_ID = "logsight-web-search"
DEFAULT_RECENCY = "noLimit"
ALLOWED_RECENCIES = frozenset({"noLimit", "oneDay", "oneWeek", "oneMonth", "oneYear"})
ZHIPU_ERROR_CODES = frozenset({"1701", "1702", "1703"})
_NGRAM_SIZE = 8
_WHITESPACE = re.compile(r"\s+")


class WebSearchError(Exception):
    """Raised when a web search cannot be completed; callers degrade to diary only."""


@dataclass(frozen=True)
class WebResult:
    title: str
    url: str
    snippet: str
    domain: str
    published_date: str | None = None


@runtime_checkable
class WebSearchProvider(Protocol):
    async def search(
        self,
        query: str,
        max_results: int = MAX_RESULTS,
        recency: str = DEFAULT_RECENCY,
        request_id: str | None = None,
    ) -> list[WebResult]: ...


class NullProvider:
    """No web search configured: always degrades to an empty result set."""

    async def search(
        self,
        query: str,
        max_results: int = MAX_RESULTS,
        recency: str = DEFAULT_RECENCY,
        request_id: str | None = None,
    ) -> list[WebResult]:
        return []


class ZhipuProvider:
    """Zhipu Web Search (`/api/paas/v4/web_search`) with snippets only."""

    def __init__(
        self,
        api_key: str,
        engine: str = "search_std",
        base_url: str = ZHIPU_WEB_SEARCH_URL,
        timeout: float = 15.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self.engine = engine or "search_std"
        self.base_url = base_url
        self.timeout = timeout
        self._client = client

    async def search(
        self,
        query: str,
        max_results: int = MAX_RESULTS,
        recency: str = DEFAULT_RECENCY,
        request_id: str | None = None,
    ) -> list[WebResult]:
        search_query = (query or "").strip()
        if not search_query:
            raise WebSearchError("zhipu web search query is empty")
        if len(search_query) > MAX_QUERY_CHARS:
            raise WebSearchError(
                f"zhipu web search query exceeds {MAX_QUERY_CHARS} characters"
            )
        count = _clamp_count(max_results)
        payload = {
            "search_query": search_query,
            "search_engine": self.engine,
            "search_intent": False,
            "count": count,
            "content_size": "medium",
            "search_recency_filter": recency if recency in ALLOWED_RECENCIES else DEFAULT_RECENCY,
            "request_id": _clean_request_id(request_id),
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            if self._client is not None:
                response = await self._client.post(self.base_url, headers=headers, json=payload)
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(self.base_url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise WebSearchError(
                f"zhipu web search request failed: {type(exc).__name__}"
            ) from exc
        return self._parse_response(response, count)

    def _parse_response(self, response: httpx.Response, count: int) -> list[WebResult]:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        code, message = _extract_error(payload)
        if response.status_code >= 400 or code is not None or message is not None:
            parts = []
            if response.status_code >= 400:
                parts.append(f"HTTP {response.status_code}")
            if code:
                parts.append(f"code {code}")
            if message:
                parts.append(message[:200])
            detail = ", ".join(parts) or "unknown error"
            raise WebSearchError(f"zhipu web search failed: {detail}")
        if not isinstance(payload, dict):
            raise WebSearchError("zhipu web search returned an unexpected payload")
        raw_results = payload.get("search_result") or []
        if not isinstance(raw_results, list):
            raise WebSearchError("zhipu web search returned an unexpected result list")
        results: list[WebResult] = []
        for item in raw_results:
            mapped = _map_result(item)
            if mapped is not None:
                results.append(mapped)
        return results[:count]


def get_web_search_provider(settings: Settings) -> WebSearchProvider:
    provider_name = str(getattr(settings, "web_search_provider", "") or "").strip().lower()
    api_key = str(getattr(settings, "zhipu_api_key", None) or "").strip()
    if provider_name != "zhipu" or not api_key:
        return NullProvider()
    engine = str(getattr(settings, "zhipu_search_engine", "") or "").strip() or "search_std"
    return ZhipuProvider(api_key, engine=engine)


def query_leaks_diary(query: str, entries: list[Entry]) -> bool:
    """Return True when any normalized 8-char window of the query appears in a diary entry.

    Queries shorter than 8 normalized characters cannot leak a phrase and are allowed.
    """
    normalized_query = _normalize(query)
    if len(normalized_query) < _NGRAM_SIZE:
        return False
    windows = {
        normalized_query[index : index + _NGRAM_SIZE]
        for index in range(len(normalized_query) - _NGRAM_SIZE + 1)
    }
    for entry in entries:
        content = _normalize(getattr(entry, "content", "") or "")
        if content and any(window in content for window in windows):
            return True
    return False


def _normalize(text: str) -> str:
    return _WHITESPACE.sub("", unicodedata.normalize("NFKC", text or "")).casefold()


def _clean_request_id(request_id: str | None) -> str:
    value = (request_id or "").strip()
    if 6 <= len(value) <= 64:
        return value
    return DEFAULT_REQUEST_ID


def _clamp_count(max_results: object) -> int:
    try:
        value = int(max_results)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        value = MAX_RESULTS
    return max(1, min(value, MAX_RESULTS))


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _extract_error(payload: object) -> tuple[str | None, str | None]:
    if not isinstance(payload, dict):
        return None, None
    error = payload.get("error")
    if isinstance(error, dict):
        return _text(error.get("code")), _text(error.get("message") or error.get("msg"))
    if isinstance(error, str) and error.strip():
        return None, error.strip()
    if error is not None and not isinstance(error, dict):
        return None, _text(error)
    code = _text(payload.get("code"))
    if code is not None and code in ZHIPU_ERROR_CODES:
        return code, _text(payload.get("message"))
    return None, None


def _map_result(item: object) -> WebResult | None:
    if not isinstance(item, dict):
        return None
    url = str(item.get("link") or "").strip()
    if not url:
        return None
    snippet = str(item.get("content") or "").strip()
    domain = str(item.get("media") or "").strip() or urlparse(url).netloc
    return WebResult(
        title=str(item.get("title") or "").strip(),
        url=url,
        snippet=snippet[:SNIPPET_MAX_CHARS],
        domain=domain,
        published_date=_text(item.get("publish_date")),
    )
