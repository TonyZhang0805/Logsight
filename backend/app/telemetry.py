from __future__ import annotations

from typing import Any


def empty_usage() -> dict[str, int]:
    return {
        "calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cache_hit_tokens": 0,
        "cache_miss_tokens": 0,
    }


def cost_usd(
    usage: dict[str, Any],
    cache_hit_per_million: float,
    cache_miss_per_million: float,
    output_per_million: float,
) -> float:
    hit = int(usage.get("cache_hit_tokens", 0) or 0)
    miss = int(usage.get("cache_miss_tokens", 0) or 0)
    tokens_out = int(usage.get("tokens_out", 0) or 0)
    return round(
        hit / 1_000_000 * cache_hit_per_million
        + miss / 1_000_000 * cache_miss_per_million
        + tokens_out / 1_000_000 * output_per_million,
        6,
    )
