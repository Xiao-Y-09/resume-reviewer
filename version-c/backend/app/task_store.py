"""Task state: SQLite is the truth, memory is a mirror.

Under 方案 C the work happens in a different process from the one serving
`GET /api/tasks/{id}`, so progress cannot live in this process's memory —
a dict here would show `queued` forever while the worker was three stages in.
Every read and write therefore goes through `queue_db`.

The in-memory mirror is kept for exactly one window: `create()` runs while
the upload is still being handled, before `runner.submit` puts anything on
the queue. Nothing outside the request has the task id yet, but the store
should still answer for it. Once the job rows exist they win, always.

The signatures are the P6 ones. Callers did not change.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from backend.app import queue_db
from backend.app.constants import STAGES

QUEUED = "queued"
FAILED = "failed"
DONE = "done"

TERMINAL_STAGES = (DONE, FAILED)


@dataclass
class TaskInputs:
    """Everything the runner needs to execute a task."""

    resume_path: str
    projects_path: str | None
    jd_texts: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)


class UnknownTask(KeyError):
    pass


_lock = threading.RLock()
_stages: dict[str, dict[str, dict[str, str | None]]] = {}
_inputs: dict[str, TaskInputs] = {}


def create(task_id: str, jd_ids: list[str]) -> None:
    """Register a task with every JD queued.

    Deliberately does not write job rows: `runner.submit` does that, after the
    inputs are safely stored. Enqueueing here would expose a claimable job
    with nothing behind it yet."""
    with _lock:
        _stages[task_id] = {
            jd_id: {"jd_id": jd_id, "stage": QUEUED, "error": None} for jd_id in jd_ids
        }


def set_inputs(task_id: str, inputs: TaskInputs) -> None:
    with _lock:
        _inputs[task_id] = inputs


def get_inputs(task_id: str) -> TaskInputs:
    """Memory first, then the queue database — a worker process has no mirror."""
    with _lock:
        cached = _inputs.get(task_id)
    if cached is not None:
        return cached

    payload = queue_db.load_inputs(task_id)
    if payload is None:
        raise UnknownTask(task_id)
    return TaskInputs(
        resume_path=payload["resume_path"],
        projects_path=payload.get("projects_path"),
        jd_texts=dict(payload.get("jd_texts") or {}),
        labels=dict(payload.get("labels") or {}),
    )


def set_stage(task_id: str, jd_id: str, stage: str, error: str | None = None) -> None:
    """The single place task progress is ever written.

    `error` is only recorded when supplied: the pipeline reports the "failed"
    stage before the caller knows why, and that later message must not be
    erased by the earlier call."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; expected one of {STAGES}")

    with _lock:
        row = (_stages.get(task_id) or {}).get(jd_id)
        if row is not None:
            row["stage"] = stage
            if error is not None:
                row["error"] = error

    queue_db.set_stage(task_id, jd_id, stage, error=error)


def get(task_id: str) -> list[dict[str, str | None]]:
    """Progress rows in the order the JDs were submitted."""
    rows = queue_db.list_task(task_id)
    if rows:
        return rows

    with _lock:
        task = _stages.get(task_id)
        if task is None:
            raise UnknownTask(task_id)
        return [dict(row) for row in task.values()]


def exists(task_id: str) -> bool:
    if queue_db.has_task(task_id):
        return True
    with _lock:
        return task_id in _stages


def jd_ids(task_id: str) -> list[str]:
    return [str(row["jd_id"]) for row in get(task_id)]


def is_finished(task_id: str) -> bool:
    """True once no JD is queued or running.

    Read from the queue's own status rather than from `stage`: the pipeline
    reports the "done" stage a moment before the worker closes the job out,
    and treating that instant as finished races the error message."""
    if queue_db.has_task(task_id):
        return queue_db.pending(task_id) == 0

    with _lock:
        task = _stages.get(task_id)
        if not task:
            return False
        return all(row["stage"] in TERMINAL_STAGES for row in task.values())


def reset() -> None:
    """Drop all task state, mirror and queue alike. Test helper."""
    with _lock:
        _stages.clear()
        _inputs.clear()
    queue_db.reset()


__all__ = [
    "DONE",
    "FAILED",
    "QUEUED",
    "TERMINAL_STAGES",
    "TaskInputs",
    "UnknownTask",
    "create",
    "exists",
    "get",
    "get_inputs",
    "is_finished",
    "jd_ids",
    "reset",
    "set_inputs",
    "set_stage",
]
