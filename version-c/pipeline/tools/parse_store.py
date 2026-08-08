"""Content-addressed storage for parsed artifacts (iron rule 9).

Why it exists: a task with N JDs must parse the resume once, not N times.
The key is sha256 of the *uploaded bytes*, so re-uploading the same resume
under a different filename still hits.

Layout: backend/data/uploads/{task_id}/parsed/{kind}_{key[:12]}.json

"Once, not N times" is a claim about concurrency, so it is enforced with a
lock rather than left to timing: `get_or_create` holds a per-artifact lock
across the whole check-compute-write, which is what makes the guarantee hold
when the runner starts several JDs of one task at the same moment. Reading
the cache, missing, and writing it are otherwise three separate steps that
two threads interleave happily — parsing the same resume twice, and racing
each other's temp file on the way out.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
UPLOADS_DIR = REPO_ROOT / "backend" / "data" / "uploads"

_KEY_PREFIX_LEN = 12

# One lock per stored artifact. Keyed by (task_id, kind, key) so two JDs of one
# task queue on the same resume while unrelated tasks stay fully parallel.
#
# SCOPE — read this before relying on it: a threading.Lock is a *single-process*
# object. Two `python -m backend.worker` processes working on two JDs of the
# same task hold two unrelated locks, so both can miss the cache and both call
# the model. What that costs is duplicated work, not corruption: `save_parsed`
# writes through a per-writer temp file and an atomic replace, so whichever
# lands second simply wins and readers never see a partial artifact.
# Making the guarantee hold across processes needs a lock the OS or the queue
# database arbitrates — an exclusive lock on a sidecar .lock file, or a row in
# `queue_db`. Deliberately not implemented here: the default deployment runs
# one worker, and a half-correct cross-process lock is worse than a documented
# single-process one. See the P7 halt report ("多 worker 与 parse 缓存").
_locks_guard = threading.Lock()
_locks: dict[tuple[str, str, str], threading.Lock] = {}


def _entry_lock(task_id: str, kind: str, key: str) -> threading.Lock:
    ident = (task_id, kind, key)
    with _locks_guard:
        lock = _locks.get(ident)
        if lock is None:
            lock = _locks[ident] = threading.Lock()
        return lock


def parsed_dir(task_id: str) -> Path:
    return UPLOADS_DIR / task_id / "parsed"


def parsed_path(task_id: str, kind: str, key: str) -> Path:
    return parsed_dir(task_id) / f"{kind}_{key[:_KEY_PREFIX_LEN]}.json"


def save_parsed(task_id: str, kind: str, key: str, data: Any) -> Path:
    """Persist one parsed artifact; returns where it landed."""
    path = parsed_path(task_id, kind, key)
    path.parent.mkdir(parents=True, exist_ok=True)

    # The temp name carries the writer's identity. A shared one lets two
    # writers of the same artifact scribble through each other's file, and on
    # Windows the second os.replace then fails outright while the first still
    # holds the handle — turning a harmless duplicate into a failed JD.
    tmp = path.parent / f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)  # atomic for readers
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def load_parsed(task_id: str, kind: str, key: str) -> Any | None:
    """Return the cached artifact, or None on miss/corruption."""
    path = parsed_path(task_id, kind, key)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def get_or_create(
    task_id: str, kind: str, key: str, compute: Callable[[], Any]
) -> Any:
    """Return the stored artifact, producing it exactly once if it is absent.

    `compute` runs at most once per (task_id, kind, key) per process, however
    many threads arrive together: the check, the computation and the write all
    happen under one lock. Latecomers block for the duration of the first
    computation and then read its result — which is the point, since the
    computation here is a model call worth seconds.

    A failing `compute` stores nothing and propagates, so the next caller
    retries rather than inheriting a half-parsed artifact.
    """
    with _entry_lock(task_id, kind, key):
        cached = load_parsed(task_id, kind, key)
        if cached is not None:
            return cached
        data = compute()
        save_parsed(task_id, kind, key, data)
        return data


__all__ = [
    "UPLOADS_DIR",
    "get_or_create",
    "load_parsed",
    "parsed_dir",
    "parsed_path",
    "save_parsed",
]
