"""Content-addressed storage for parsed artifacts (iron rule 9).

Why it exists: a task with N JDs must parse the resume once, not N times.
The key is sha256 of the *uploaded bytes*, so re-uploading the same resume
under a different filename still hits.

Layout: backend/data/uploads/{task_id}/parsed/{kind}_{key[:12]}.json

Thread safety: content addressing means concurrent JDs of the same task
resolve the resume to the *same* path, so under a parallel runner they would
write the same file at the same time. Two defences, because either alone
leaves a hole:

  * a lock serialises writers inside this process, and
  * each write goes to a tmp file unique to its process and thread.

Without the unique name, two writers share one tmp path and can interleave
their bytes; the atomic replace then publishes a torn artifact, which
`load_parsed` reads as a cache miss — silently re-parsing and costing the
model call the cache exists to avoid.

Plan A drives this serially and never trips it. It is fixed here anyway so
the baseline is code-equivalent to the parallel plans it is compared against.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
UPLOADS_DIR = REPO_ROOT / "backend" / "data" / "uploads"

_KEY_PREFIX_LEN = 12

_lock = threading.RLock()


def parsed_dir(task_id: str) -> Path:
    return UPLOADS_DIR / task_id / "parsed"


def parsed_path(task_id: str, kind: str, key: str) -> Path:
    return parsed_dir(task_id) / f"{kind}_{key[:_KEY_PREFIX_LEN]}.json"


def _tmp_path(path: Path) -> Path:
    """A scratch name no other writer can be using."""
    return path.parent / f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"


def save_parsed(task_id: str, kind: str, key: str, data: Any) -> Path:
    """Persist one parsed artifact; returns where it landed."""
    path = parsed_path(task_id, kind, key)
    payload = json.dumps(data, ensure_ascii=False, indent=2)

    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _tmp_path(path)
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)  # atomic publish
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    return path


def load_parsed(task_id: str, kind: str, key: str) -> Any | None:
    """Return the cached artifact, or None on miss/corruption."""
    path = parsed_path(task_id, kind, key)
    with _lock:
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None


__all__ = ["UPLOADS_DIR", "load_parsed", "parsed_dir", "parsed_path", "save_parsed"]
