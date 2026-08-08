"""The one and only door to the local model server (iron rule 4).

No other module under backend/ or pipeline/ may mention the provider or its
port. Everything else goes through `chat()` / `embed()` here.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

from pipeline.constants import (
    CHAT_MODEL,
    EMBED_DIM,
    EMBED_MODEL,
    MAX_RETRIES,
    TIMEOUT_S,
)

# Declared here rather than in constants.py so that iron rule 4's grep
# ("ollama|11434" outside this file) stays clean.
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

_RETRY_BACKOFF_S = 1.0


class LLMError(RuntimeError):
    """Transport/protocol failure after all retries were spent."""


def _post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST with MAX_RETRIES retries on transport / 5xx errors."""
    url = f"{OLLAMA_BASE_URL.rstrip('/')}{path}"
    attempts = MAX_RETRIES + 1
    last_err: Exception | None = None

    for attempt in range(attempts):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:  # noqa: BLE001 - retried then re-raised as LLMError
            last_err = exc
            if attempt < attempts - 1:
                time.sleep(_RETRY_BACKOFF_S * (attempt + 1))

    raise LLMError(f"POST {path} failed after {attempts} attempts: {last_err}") from last_err


def chat(prompt: str, *, model: str = CHAT_MODEL, temperature: float = 0.1) -> str:
    """Send a single-turn prompt, return the assistant text."""
    data = _post(
        "/api/chat",
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {"temperature": temperature},
        },
    )
    content = (data.get("message") or {}).get("content")
    if not isinstance(content, str):
        raise LLMError(f"chat returned no message content: {data!r}")
    return content


def embed(text: str, *, model: str = EMBED_MODEL) -> list[float]:
    """Embed one string. Length is asserted against EMBED_DIM."""
    data = _post("/api/embed", {"model": model, "input": text})

    vectors = data.get("embeddings")
    if isinstance(vectors, list) and vectors and isinstance(vectors[0], list):
        vector = vectors[0]
    elif isinstance(data.get("embedding"), list):  # legacy endpoint shape
        vector = data["embedding"]
    else:
        raise LLMError(f"embed returned no vector: {list(data)!r}")

    if len(vector) != EMBED_DIM:
        raise ValueError(
            f"embedding dimension mismatch: expected {EMBED_DIM}, got {len(vector)}"
        )
    return [float(x) for x in vector]


__all__ = ["LLMError", "chat", "embed"]
