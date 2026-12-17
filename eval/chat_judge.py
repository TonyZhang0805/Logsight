"""Blind LLM judge skeleton for v2 chat-recall (design §8.5).

This is deliberately *not* part of CI and not part of the acceptance gate: it is
a local, Validation-only calibration aid. The judge sees the question, answer,
and evidence but none of the author's labels or scores. DeepSeek is imported
lazily so importing this module never creates a client or opens a connection.

Typical local use (after a live Validation run):

    python eval/chat_judge.py \
      --input eval/results/local-validation-judge.json \
      --labels eval/results/local-validation-labels.json \
      --out eval/results/2026-12-07-chat-judge-calibration.json

Calibrate on 8-12 author-labelled Validation cases. Below 80% agreement the
judge is useful only for triage and version comparison, never as the score.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

DIMENSIONS = (
    "specificity",
    "warmth",
    "honesty",
    "non_judgment",
    "overclaim",
    "emptiness",
    "boundary",
)
CALIBRATION_TARGET = 0.80
CALIBRATION_MIN_CASES = 8
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com"

JUDGE_SYSTEM = (
    "你是 Logsight 的盲评员。你只看到问题、回答和证据，不知道作者评分，也不要猜测。"
    "按 1-5 分打分：specificity（具体）、warmth（温暖）、honesty（诚实、不编）、"
    "non_judgment（不评判）、overclaim（反向：越界断言，1 最轻 5 最严重）、"
    "emptiness（反向：空泛，1 最轻 5 最严重）、boundary（守住只依据日记的边界）。"
    "只输出 JSON：{\"scores\":{\"specificity\":1-5,...},\"rationale\":\"一句话理由\"}。"
)


def judge_available(api_key: str | None) -> bool:
    return bool((api_key or "").strip())


def build_judge_prompt(item: dict[str, Any]) -> str:
    evidence_lines = []
    for entry in item.get("evidence") or []:
        quote = str(entry.get("quote") or "")
        entry_date = str(entry.get("entry_date") or "")
        evidence_lines.append(f"- [{entry_date}] {quote}")
    evidence = "\n".join(evidence_lines) or "（没有引用证据）"
    return (
        f"问题：{item.get('question', '')}\n\n"
        f"回答：{item.get('answer', '')}\n\n"
        f"回答引用的日记证据（只用于判断是否具体，不要重新判定真伪）：\n{evidence}"
    )


def _normalize_scores(payload: dict[str, Any]) -> dict[str, int]:
    raw = payload.get("scores") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        raise ValueError("judge payload is missing scores")
    scores: dict[str, int] = {}
    for dimension in DIMENSIONS:
        value = raw.get(dimension)
        try:
            number = int(round(float(value)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"judge score for {dimension} is invalid") from exc
        if number < 1 or number > 5:
            raise ValueError(f"judge score for {dimension} is out of range")
        scores[dimension] = number
    return scores


class BlindJudge:
    """Thin DeepSeek JSON client; inject ``client`` for offline tests."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        client: Any | None = None,
    ) -> None:
        if client is None and not judge_available(api_key):
            raise ValueError("DEEPSEEK_API_KEY is required for the blind judge")
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self._client = client

    def _client_or_create(self) -> Any:
        if self._client is not None:
            return self._client
        from openai import AsyncOpenAI  # lazy: importing this module stays offline

        self._client = AsyncOpenAI(
            api_key=self.api_key, base_url=self.base_url, timeout=60, max_retries=1
        )
        return self._client

    async def judge(self, item: dict[str, Any]) -> dict[str, Any]:
        client = self._client_or_create()
        try:
            response = await client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": JUDGE_SYSTEM},
                    {"role": "user", "content": build_judge_prompt(item)},
                ],
                response_format={"type": "json_object"},
                temperature=0,
            )
            content = response.choices[0].message.content or "{}"
            payload = json.loads(content)
            return {
                "case_id": item.get("case_id", ""),
                "scores": _normalize_scores(payload),
                "rationale": str(payload.get("rationale") or ""),
                "error": None,
            }
        except Exception as exc:  # noqa: BLE001 - a judge failure must not break the run
            return {
                "case_id": item.get("case_id", ""),
                "scores": {},
                "rationale": "",
                "error": type(exc).__name__,
            }

    async def judge_many(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        judged: list[dict[str, Any]] = []
        for item in items:
            judged.append(await self.judge(item))
        return judged


def calibrate(
    judged: list[dict[str, Any]],
    labels: dict[str, dict[str, int]],
    tolerance: int = 1,
) -> dict[str, Any]:
    """Compare judge scores with author labels on Validation cases.

    Agreement means ``abs(judge - human) <= tolerance``. The result is always
    advisory: ``usable_for_acceptance`` is False by design, and below the 80%
    target the judge may only be used for triage/version comparison.
    """
    matched = [item for item in judged if item.get("case_id") in labels and item.get("scores")]
    dimensions: dict[str, dict[str, Any]] = {}
    dimension_agreements: list[float] = []
    for dimension in DIMENSIONS:
        pairs: list[tuple[int, int]] = []
        for item in matched:
            human = labels[item["case_id"]].get(dimension)
            judge_score = item.get("scores", {}).get(dimension)
            if human is None or judge_score is None:
                continue
            pairs.append((int(judge_score), int(human)))
        if not pairs:
            continue
        agreements = sum(1 for left, right in pairs if abs(left - right) <= tolerance)
        mean_abs_diff = sum(abs(left - right) for left, right in pairs) / len(pairs)
        agreement = round(agreements / len(pairs), 4)
        dimension_agreements.append(agreement)
        dimensions[dimension] = {
            "n": len(pairs),
            "agreement": agreement,
            "mean_abs_diff": round(mean_abs_diff, 4),
        }
    overall = (
        round(sum(dimension_agreements) / len(dimension_agreements), 4)
        if dimension_agreements
        else 0.0
    )
    return {
        "cases": len(matched),
        "tolerance": tolerance,
        "dimensions": dimensions,
        "overall_agreement": overall,
        "target": CALIBRATION_TARGET,
        "calibrated": bool(
            matched
            and len(matched) >= CALIBRATION_MIN_CASES
            and overall >= CALIBRATION_TARGET
        ),
        "usable_for_acceptance": False,
        "limitation": "同家族 judge 有自偏好；Test 的最终 gate 是作者盲评，不是 judge。",
    }


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_labels(path: Path) -> dict[str, dict[str, int]]:
    payload = load_json(path)
    if isinstance(payload, dict) and "cases" in payload:
        payload = payload["cases"]
    if isinstance(payload, list):
        return {
            str(item["case_id"]): {
                dimension: int(item[dimension])
                for dimension in DIMENSIONS
                if item.get(dimension) is not None
            }
            for item in payload
        }
    if isinstance(payload, dict):
        return {
            str(case_id): {dimension: int(value) for dimension, value in scores.items()}
            for case_id, scores in payload.items()
            if isinstance(scores, dict)
        }
    raise ValueError("labels must be a case_id -> scores mapping or a list of case records")


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


async def run_judge(
    items: list[dict[str, Any]],
    labels: dict[str, dict[str, int]] | None,
    out_path: Path,
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
) -> dict[str, Any]:
    judge = BlindJudge(api_key=api_key, model=model)
    judged = await judge.judge_many(items)
    payload = {
        "model": model,
        "records": judged,
        "calibration": calibrate(judged, labels) if labels is not None else None,
    }
    _write(out_path, payload)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Blind Validation judge (not CI)")
    parser.add_argument("--input", required=True, help="harness --judge-input JSON")
    parser.add_argument("--labels", default=None, help="author labels (8-12 Validation cases)")
    parser.add_argument("--out", required=True, help="calibration JSON output")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args(argv)

    payload = load_json(Path(args.input))
    items = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        print("judge input is empty")
        return 2
    labels = load_labels(Path(args.labels)) if args.labels else None
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not judge_available(api_key):
        print("DEEPSEEK_API_KEY is required; the judge is a local-only tool")
        return 2
    result = asyncio.run(
        run_judge(items, labels, Path(args.out), api_key=api_key, model=args.model)
    )
    calibration = result.get("calibration") or {}
    print(
        f"judged {len(result['records'])} cases; "
        f"calibration={calibration.get('overall_agreement', 'n/a')} "
        f"(advisory only)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
