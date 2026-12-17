"""Incremental extraction of the human-readable answer from streamed JSON.

The model still returns one JSON object (``ChatAction``), but OpenAI-compatible
streams deliver it in arbitrary fragments. We only surface the ``answer`` field
once the JSON has told us this is an ``answer`` action; tool-call JSON never
leaks into the UI as a draft.
"""

from __future__ import annotations

import json
import re

_ACTION = re.compile(r'"action"\s*:\s*"(tool|answer)"')
_ANSWER_KEY = re.compile(r'"answer"\s*:\s*"')
_INCOMPLETE_UNICODE = re.compile(r"\\u[0-9a-fA-F]{0,3}$")


class AnswerStreamExtractor:
    """Feed raw model deltas; get newly decoded answer text back."""

    def __init__(self) -> None:
        self.raw = ""
        self.action: str | None = None
        self._emitted = ""

    def feed(self, delta: str) -> str:
        if not delta:
            return ""
        self.raw += delta
        if self.action is None:
            match = _ACTION.search(self.raw)
            if match is not None:
                self.action = match.group(1)
        if self.action == "tool":
            return ""
        key = _ANSWER_KEY.search(self.raw)
        if key is None:
            return ""
        # Some providers omit the explicit ``action`` field; ChatAction defaults
        # to answer. Stream as soon as the answer field appears, but keep the
        # tool suppression above. If a later action turns out to be tool, the
        # pipeline retracts the draft before using the tool result.
        if self.action is None:
            self.action = "answer"
        prefix = self._string_prefix(key.end())
        decoded = _decode_json_string(prefix)
        if decoded is None or not decoded.startswith(self._emitted):
            return ""
        new = decoded[len(self._emitted) :]
        self._emitted = decoded
        return new

    def _string_prefix(self, start: int) -> str:
        chars: list[str] = []
        escaped = False
        index = start
        while index < len(self.raw):
            char = self.raw[index]
            if escaped:
                chars.append(char)
                escaped = False
                index += 1
                continue
            if char == "\\":
                chars.append(char)
                escaped = True
                index += 1
                continue
            if char == '"':
                break
            chars.append(char)
            index += 1
        prefix = "".join(chars)
        if escaped:
            prefix = prefix[:-1]
        return _INCOMPLETE_UNICODE.sub("", prefix)


def _decode_json_string(prefix: str) -> str | None:
    try:
        value = json.loads(f'"{prefix}"')
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, str) else None
