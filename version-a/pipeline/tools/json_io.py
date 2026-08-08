"""Coax strict JSON out of a chat model.

Local models like to wrap JSON in prose or code fences, so we scan for the
first balanced object/array instead of trusting `json.loads` on the raw reply.
Callers pass a `validate` hook; a validation failure is retried with the
reason appended, then raises — never silently repaired (no invented data).
"""

from __future__ import annotations

import json
from typing import Any, Callable

from pipeline import llm_client
from pipeline.constants import JSON_RETRY


class JSONParseError(ValueError):
    """The model did not produce usable JSON within the retry budget."""


def _find_balanced_span(text: str) -> tuple[int, int] | None:
    """Locate the first complete {...} or [...] region, string-aware."""
    start = None
    for i, ch in enumerate(text):
        if ch in "{[":
            start = i
            break
    if start is None:
        return None

    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escaped = False

    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return start, i + 1
    return None


def extract_json(text: str) -> Any:
    """Parse the first JSON value embedded in `text`."""
    if not isinstance(text, str) or not text.strip():
        raise JSONParseError("empty model reply")

    stripped = text.strip()
    # fast path: the whole reply is already JSON
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    span = _find_balanced_span(stripped)
    if span is None:
        raise JSONParseError(f"no JSON object or array found in reply: {stripped[:200]!r}")

    candidate = stripped[span[0] : span[1]]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise JSONParseError(f"malformed JSON in reply: {exc}") from exc


def chat_json(
    prompt: str,
    *,
    validate: Callable[[Any], Any] | None = None,
    retries: int = JSON_RETRY,
) -> Any:
    """chat() -> JSON -> validate(), retrying `retries` times on failure.

    `validate` may return a normalised value; whatever it returns is what the
    caller gets back."""
    last_error: Exception | None = None
    current = prompt

    for attempt in range(retries + 1):
        try:
            reply = llm_client.chat(current)
            data = extract_json(reply)
            return validate(data) if validate else data
        except Exception as exc:  # noqa: BLE001 - surfaced as JSONParseError below
            last_error = exc
            if attempt < retries:
                current = (
                    f"{prompt}\n\n"
                    f"Your previous answer was rejected: {exc}\n"
                    "Return ONLY valid JSON matching the required schema. "
                    "No prose, no markdown fences, no explanation."
                )

    raise JSONParseError(
        f"model failed to produce valid JSON after {retries + 1} attempts: {last_error}"
    ) from last_error


__all__ = ["JSONParseError", "chat_json", "extract_json"]
