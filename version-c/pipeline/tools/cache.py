"""Content-addressed caching (iron rule 9).

Every cache key is sha256 of the *content*. Never a filename, never a
timestamp — so the same resume uploaded twice reuses the same work, and a
renamed file does not silently miss.

Two layers for embeddings: a process-local dict in front of a JSON file on
disk, so a restarted process still hits.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

from pipeline import llm_client

CACHE_DIR = Path(__file__).resolve().parents[1] / ".cache"
_EMBEDDINGS_FILENAME = "embeddings.json"

_lock = threading.RLock()
_memory: dict[str, list[float]] = {}
_disk_loaded = False


def cache_key(content: bytes | str) -> str:
    """sha256 hex digest of the content. Shared by the embed and parse caches."""
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def _embeddings_path() -> Path:
    return CACHE_DIR / _EMBEDDINGS_FILENAME


def _load_disk() -> None:
    """Pull the on-disk layer into memory once per process."""
    global _disk_loaded
    if _disk_loaded:
        return
    path = _embeddings_path()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key, vector in raw.items():
                    if isinstance(vector, list):
                        _memory[key] = [float(x) for x in vector]
        except (json.JSONDecodeError, OSError, ValueError):
            # a corrupt cache is not a reason to fail an analysis
            pass
    _disk_loaded = True


def _write_disk() -> None:
    path = _embeddings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(_memory), encoding="utf-8")
    tmp.replace(path)


def cached_embed(text: str) -> list[float]:
    """Embed `text`, hitting memory then disk before calling the model."""
    key = cache_key(text)
    with _lock:
        _load_disk()
        hit = _memory.get(key)
        if hit is not None:
            return list(hit)

    vector = llm_client.embed(text)

    with _lock:
        _memory[key] = list(vector)
        _write_disk()
    return list(vector)


def reset_memory_cache() -> None:
    """Drop the in-process layer, keeping the disk layer.

    Models a process restart — used by tests to prove the disk layer hits."""
    global _disk_loaded
    with _lock:
        _memory.clear()
        _disk_loaded = False


def clear_all() -> None:
    """Drop both layers. Test helper."""
    global _disk_loaded
    with _lock:
        _memory.clear()
        _disk_loaded = False
        path = _embeddings_path()
        if path.exists():
            path.unlink()


__all__ = ["CACHE_DIR", "cache_key", "cached_embed", "clear_all", "reset_memory_cache"]
