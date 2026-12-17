#!/usr/bin/env python3
"""Minimal Zhipu Web Search smoke test.

Reads ZHIPU_* from .env.local, makes one benign search request, and prints
only the HTTP status, result count, and public result titles/links.
It never prints the API key.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env.local"
ENDPOINT = "https://open.bigmodel.cn/api/paas/v4/web_search"
ALLOWED_ENGINES = {
    "search_std",
    "search_pro",
    "search_pro_sogou",
    "search_pro_quark",
}


def read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if not ENV_FILE.exists():
        return values
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[7:].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name] = value
    return values


def main() -> int:
    env = read_env()
    key = env.get("ZHIPU_API_KEY", "").strip()
    if not key:
        print("未配置 ZHIPU_API_KEY。先运行：make zhipu-key", file=sys.stderr)
        return 2

    engine = env.get("ZHIPU_SEARCH_ENGINE", "search_std").strip() or "search_std"
    if engine not in ALLOWED_ENGINES:
        print(
            f"ZHIPU_SEARCH_ENGINE={engine!r} 不在支持列表：{sorted(ALLOWED_ENGINES)}",
            file=sys.stderr,
        )
        return 2

    payload = {
        "search_query": "示例城市 天气",
        "search_engine": engine,
        "search_intent": False,
        "count": 3,
        "content_size": "medium",
        "search_recency_filter": "noLimit",
        "request_id": "logsight-search-smoke",
    }
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "Logsight/0.1",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            status = response.status
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"HTTP {exc.code}")
        try:
            error = json.loads(body).get("error", {})
            print("error:", error.get("code"), error.get("message"))
        except (json.JSONDecodeError, AttributeError):
            print(body[:300])
        return 1
    except Exception as exc:  # noqa: BLE001 - smoke test should be readable
        print(f"请求失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"HTTP {status}")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        print("响应不是 JSON：", body[:300])
        return 1

    if "error" in data:
        error = data["error"]
        print("error:", error.get("code"), error.get("message"))
        return 1

    results = data.get("search_result") or []
    print(f"results: {len(results)}")
    for item in results[:3]:
        print("-", item.get("title", ""))
        print(" ", item.get("link", ""))
    if not results:
        print("没有返回结果；key 可能有效，但请检查引擎 / 查询 / 账户额度。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
